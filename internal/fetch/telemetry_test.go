package fetch

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"
)

func TestTransferTelemetryReportsBodiesAndKeepsSensitiveDataAbsent(t *testing.T) {
	c, l := newTestClient(t, 128)
	events := []TransferEvent{}
	c.cfg.Observe = func(e TransferEvent) { events = append(events, e) }
	c.transport = roundTrip(func(*http.Request) (*http.Response, error) { return response(200, `{"sensitive":"body"}`, nil), nil })
	capture, err := c.Get(context.Background(), "https://example.com/catalog?private=query")
	if err != nil {
		t.Fatal(err)
	}
	if len(events) != 4 || events[0].Stage != "reserved" || events[1].Stage != "headers" || events[2].Stage != "body_progress" || events[3].Stage != "hop_finished" {
		t.Fatalf("events: %+v", events)
	}
	final := events[3]
	if !final.Complete || !final.Settled || final.Status != 200 || final.BodyBytes != capture.Hops[0].BodyBytes || len(l.settlements) != 1 {
		t.Fatalf("bad accounting telemetry: %+v", final)
	}
	for _, e := range events {
		if e.Version != "acquisition-transfer-event-v1" || e.At.IsZero() || e.ReservationID != capture.Hops[0].ReservationID || e.Kind != "catalog_metadata" {
			t.Fatalf("missing ledger lineage: %+v", e)
		}
		b, _ := json.Marshal(e)
		for _, secret := range []string{"example.com", "sensitive", "private", "query"} {
			if strings.Contains(string(b), secret) {
				t.Fatal("telemetry leaked source material")
			}
		}
	}
}

type interruptedBody struct{ sent bool }

func (b *interruptedBody) Read(p []byte) (int, error) {
	if b.sent {
		return 0, io.ErrUnexpectedEOF
	}
	b.sent = true
	return copy(p, "partial"), nil
}
func (*interruptedBody) Close() error { return nil }

func TestTransferTelemetryDistinguishesIncompleteAndUnsettledBodies(t *testing.T) {
	for _, kind := range []string{"truncated", "settlement", "overflow", "transport", "budget"} {
		t.Run(kind, func(t *testing.T) {
			c, l := newTestClient(t, 8)
			events := []TransferEvent{}
			c.cfg.Observe = func(e TransferEvent) { events = append(events, e) }
			if kind == "budget" {
				l.deny = true
			}
			if kind == "settlement" {
				l.settleErr = errors.New("unavailable")
			}
			c.transport = roundTrip(func(*http.Request) (*http.Response, error) {
				if kind == "transport" {
					return nil, errors.New("network lost")
				}
				if kind == "truncated" {
					return &http.Response{StatusCode: 200, Header: http.Header{}, Body: &interruptedBody{}}, nil
				}
				if kind == "overflow" {
					return response(200, strings.Repeat("x", 20), nil), nil
				}
				return response(200, "{}", nil), nil
			})
			if _, err := c.Get(context.Background(), "https://example.com/"); err == nil {
				t.Fatal("expected failure")
			}
			if kind == "budget" {
				if len(events) != 0 {
					t.Fatal("unadmitted request emitted transfer event")
				}
				return
			}
			final := events[len(events)-1]
			if final.Stage != "hop_finished" {
				t.Fatal("missing finish event")
			}
			if kind == "settlement" {
				if !final.Complete || final.Settled {
					t.Fatal("settlement failure hidden")
				}
			} else if kind == "overflow" {
				if final.Complete || !final.Settled || final.BodyBytes != 9 {
					t.Fatal("overflow completion misreported")
				}
			} else if final.Complete || final.Settled {
				t.Fatalf("uncertain transfer reported complete: %+v", final)
			}
		})
	}
}
