package platform

import (
	"context"
	"encoding/json"

	"github.com/jackc/pgx/v5"
	"github.com/phuyalgaurav/bizdar/contracts"
)

type BudgetReservation struct {
	SchemaVersion    string         `json:"schema_version"`
	ReservationID    string         `json:"reservation_id"`
	BudgetID         string         `json:"budget_id"`
	JobID            *string        `json:"job_id"`
	RequestAllowance int64          `json:"request_allowance"`
	ByteAllowance    int64          `json:"byte_allowance"`
	Accounting       string         `json:"accounting"`
	Extensions       map[string]any `json:"extensions"`
}

// BudgetLedger calls the same reservation/settlement functions as Python.
// A reservation is admission data, not proof that an HTTP transport enforces it.
type BudgetLedger struct{ conn *pgx.Conn }

func NewBudgetLedger(conn *pgx.Conn) (*BudgetLedger, error) {
	if err := requireIdle(conn); err != nil {
		return nil, err
	}
	return &BudgetLedger{conn: conn}, nil
}

func (l *BudgetLedger) Reserve(ctx context.Context, r BudgetReservation) error {
	if err := requireIdle(l.conn); err != nil {
		return err
	}
	if r.Extensions == nil {
		r.Extensions = map[string]any{}
	}
	wire, err := json.Marshal(r)
	if err != nil {
		return err
	}
	if err := contracts.Validate("jobs/budget-reservation", wire); err != nil {
		return err
	}
	extensions, err := json.Marshal(r.Extensions)
	if err != nil {
		return err
	}
	_, err = l.conn.Exec(ctx, `SELECT bizdar_reserve_budget($1,$2,$3,$4,$5,$6,$7)`,
		r.ReservationID, r.BudgetID, r.RequestAllowance, r.ByteAllowance, r.Accounting, r.JobID, extensions)
	return err
}

func (l *BudgetLedger) Settle(ctx context.Context, id string, requests, byteCount int64) error {
	if err := requireIdle(l.conn); err != nil {
		return err
	}
	_, err := l.conn.Exec(ctx, `SELECT bizdar_settle_budget($1,$2,$3)`, id, requests, byteCount)
	return err
}
