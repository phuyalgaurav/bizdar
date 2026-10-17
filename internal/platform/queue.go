// Package platform provides shared runtime primitives for Go workers.
package platform

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"sort"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/phuyalgaurav/bizdar/contracts"
)

var ErrStaleLease = errors.New("job lease is no longer current")
var ErrInputConflict = errors.New("fingerprint reused with different job inputs")

type Job struct {
	SchemaVersion    string         `json:"schema_version"`
	JobID            string         `json:"job_id"`
	JobType          string         `json:"job_type"`
	InputFingerprint string         `json:"input_fingerprint"`
	PayloadRef       string         `json:"payload_ref"`
	AvailableAt      time.Time      `json:"available_at"`
	EntityID         *string        `json:"entity_id"`
	MissionID        *string        `json:"mission_id"`
	AttemptCount     int            `json:"attempt_count"`
	Extensions       map[string]any `json:"extensions"`
}

type ClaimedJob struct {
	Job
	LeaseToken    string    `json:"lease_token"`
	Deadline      time.Time `json:"deadline"`
	WorkerID      string    `json:"worker_id"`
	ReservationID *string   `json:"reservation_id"`
}

// Queue owns one idle connection per worker; pgx.Conn is not goroutine safe.
// No transaction is retained while the caller performs network/model work.
type Queue struct{ conn *pgx.Conn }

func NewQueue(conn *pgx.Conn) (*Queue, error) {
	q := &Queue{conn: conn}
	if err := q.idle(); err != nil {
		return nil, err
	}
	return q, nil
}

func (q *Queue) idle() error {
	return requireIdle(q.conn)
}

func requireIdle(conn *pgx.Conn) error {
	if conn == nil || conn.IsClosed() || conn.PgConn().TxStatus() != 'I' {
		return errors.New("queue requires an open, idle connection")
	}
	return nil
}

func queueError(err error) error {
	var databaseError *pgconn.PgError
	if errors.As(err, &databaseError) {
		switch databaseError.Code {
		case "BZ001":
			return fmt.Errorf("%w", ErrInputConflict)
		case "BZ002":
			return fmt.Errorf("%w", ErrStaleLease)
		}
	}
	return err
}

type queryer interface {
	QueryRow(context.Context, string, ...any) pgx.Row
}

func enqueue(ctx context.Context, conn queryer, job Job, maxAttempts int) (string, error) {
	if job.Extensions == nil {
		job.Extensions = map[string]any{}
	}
	wire, err := json.Marshal(job)
	if err != nil {
		return "", err
	}
	if err := contracts.Validate("jobs/job-envelope", wire); err != nil {
		return "", err
	}
	if job.AttemptCount != 0 {
		return "", errors.New("attempt_count is assigned by the queue")
	}
	extensions, err := json.Marshal(job.Extensions)
	if err != nil {
		return "", err
	}
	var id string
	err = conn.QueryRow(ctx, `SELECT bizdar_enqueue_job($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)::text`,
		job.JobID, job.SchemaVersion, job.JobType, job.InputFingerprint, job.PayloadRef,
		job.AvailableAt, job.EntityID, job.MissionID, maxAttempts, extensions).Scan(&id)
	return id, queueError(err)
}

func (q *Queue) Enqueue(ctx context.Context, job Job, maxAttempts int) (string, error) {
	if err := q.idle(); err != nil {
		return "", err
	}
	return enqueue(ctx, q.conn, job, maxAttempts)
}

func (q *Queue) Claim(ctx context.Context, worker string, leaseSeconds int, types []string) (*ClaimedJob, error) {
	if err := q.idle(); err != nil {
		return nil, err
	}
	var job ClaimedJob
	var extensions []byte
	err := q.conn.QueryRow(ctx, `SELECT schema_version, id::text, job_type, input_fingerprint,
        payload_ref, available_at, entity_id::text, mission_id::text, attempt_count,
        extensions, lease_token::text, lease_until, worker_id
        FROM bizdar_claim_job($1,$2,$3)`, worker, leaseSeconds, types).Scan(
		&job.SchemaVersion, &job.JobID, &job.JobType, &job.InputFingerprint, &job.PayloadRef,
		&job.AvailableAt, &job.EntityID, &job.MissionID, &job.AttemptCount, &extensions,
		&job.LeaseToken, &job.Deadline, &job.WorkerID)
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	decoder := json.NewDecoder(bytes.NewReader(extensions))
	decoder.UseNumber()
	if err := decoder.Decode(&job.Extensions); err != nil {
		return nil, err
	}
	return &job, nil
}

func (q *Queue) Heartbeat(ctx context.Context, id, token string, leaseSeconds int) (time.Time, error) {
	if err := q.idle(); err != nil {
		return time.Time{}, err
	}
	var deadline time.Time
	err := q.conn.QueryRow(ctx, `SELECT bizdar_heartbeat_job($1,$2,$3)`, id, token, leaseSeconds).Scan(&deadline)
	return deadline, queueError(err)
}

func (q *Queue) Finish(ctx context.Context, id, token, result string, followups []Job) error {
	if err := q.idle(); err != nil {
		return err
	}
	tx, err := q.conn.Begin(ctx)
	if err != nil {
		return err
	}
	defer tx.Rollback(ctx)
	if _, err = tx.Exec(ctx, `SELECT bizdar_finish_job($1,$2,$3)`, id, token, result); err != nil {
		return queueError(err)
	}
	// Copy before sorting so callers keep ownership of their slices.
	ordered := append([]Job(nil), followups...)
	sort.Slice(ordered, func(i, j int) bool {
		if ordered[i].JobType != ordered[j].JobType {
			return ordered[i].JobType < ordered[j].JobType
		}
		return ordered[i].InputFingerprint < ordered[j].InputFingerprint
	})
	for _, job := range ordered {
		if _, err = enqueue(ctx, tx, job, 3); err != nil {
			return err
		}
	}
	return tx.Commit(ctx)
}

func (q *Queue) Fail(ctx context.Context, id, token, kind string, retryable bool, available time.Time) error {
	if err := q.idle(); err != nil {
		return err
	}
	_, err := q.conn.Exec(ctx, `SELECT bizdar_fail_job($1,$2,$3,$4,$5)`, id, token, kind, retryable, available)
	return queueError(err)
}

func (q *Queue) ReapExpired(ctx context.Context) (int, error) {
	if err := q.idle(); err != nil {
		return 0, err
	}
	var count int
	err := q.conn.QueryRow(ctx, `SELECT bizdar_reap_jobs()`).Scan(&count)
	return count, err
}
