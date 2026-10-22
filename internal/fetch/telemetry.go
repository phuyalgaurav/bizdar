package fetch

import (
	"io"
	"time"
)

// TransferEvent reports application-body progress, not full wire accounting or
// successful publication. ReservationID joins the existing ledger provenance.
// URLs, headers and body contents are deliberately absent from this log record.
type TransferEvent struct {
	Version       string    `json:"version"`
	At            time.Time `json:"at"`
	ReservationID string    `json:"reservation_id"`
	Kind          string    `json:"kind"`
	Stage         string    `json:"stage"`
	Status        int       `json:"status,omitempty"`
	BodyBytes     int64     `json:"observed_body_bytes"`
	Complete      bool      `json:"body_complete"`
	Settled       bool      `json:"budget_settled"`
}

func (c *Client) emit(event TransferEvent) {
	if c.cfg.Observe == nil {
		return
	}
	event.Version = "acquisition-transfer-event-v1"
	event.At = time.Now().UTC()
	c.observerMu.Lock()
	defer c.observerMu.Unlock()
	c.cfg.Observe(event)
}

type observedReader struct {
	reader   io.Reader
	event    *TransferEvent
	emit     func(TransferEvent)
	reported int64
	last     time.Time
}

func (r *observedReader) Read(p []byte) (int, error) {
	n, err := r.reader.Read(p)
	r.event.BodyBytes += int64(n)
	if n > 0 && (r.reported == 0 || r.event.BodyBytes-r.reported >= 65536 || time.Since(r.last) >= time.Second) {
		r.event.Stage = "body_progress"
		r.emit(*r.event)
		r.reported, r.last = r.event.BodyBytes, time.Now()
	}
	return n, err
}
