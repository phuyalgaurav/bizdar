package fetch

// Anonymous Exa MCP is a bounded public API, separate from the local metasearch
// transport. Its generated snippets are discovery material, never identity or
// website-absence proof. Original response bytes remain in the replay artifact.
import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/phuyalgaurav/bizdar/internal/platform"
)

const ExaInputVersion = "anonymous-exa-search-v1"
const ExaSearchVersion = "anonymous-exa-search-run-v1"
const exaProfile = "anonymous-exa-mcp-v1"
const exaOrigin = "https://mcp.exa.ai"
const exaHost = "mcp.exa.ai"
const exaBodyLimit = 512 << 10
const exaAllowance = 3 << 20
const exaDailyLimit = 40 // Below the published default anonymous quota; never promises unlimited access.
const exaObjective = "Find the official website and directory profiles for this exact business. Include possible company websites, hosted company sites and public business contact facts. Do not assume a website is absent. Exclude unrelated businesses."

var errExaRateLimit = errors.New("anonymous Exa quota unavailable")

type exaQuota struct {
	Version   string    `json:"version"`
	Host      string    `json:"host"`
	StartedAt time.Time `json:"started_at"`
	Used      int       `json:"used"`
}

func (l *SharedLease) useExaQuota(now time.Time) (exaQuota, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	var q exaQuota
	if l.released || l.host != exaHost {
		return q, ErrAdmissionStore
	}
	err := l.owner.read("anonymous-exa-quota.json", &q)
	if err != nil {
		// A missing private file initializes the first window. Corruption is never
		// repaired by dropping usage or silently creating another provider identity.
		if !errors.Is(err, os.ErrNotExist) {
			return q, fmt.Errorf("%w: anonymous quota unavailable", ErrAdmissionStore)
		}
	}
	if err != nil {
		q = exaQuota{Version: exaProfile, Host: exaHost, StartedAt: now}
	}
	if q.Version != exaProfile || q.Host != exaHost || q.StartedAt.IsZero() || q.Used < 0 || q.Used > exaDailyLimit {
		return q, fmt.Errorf("%w: anonymous quota differs", ErrAdmissionStore)
	}
	if !now.Before(q.StartedAt.Add(24 * time.Hour)) {
		q.StartedAt, q.Used = now, 0
	}
	if now.Before(q.StartedAt) || q.Used == exaDailyLimit {
		return q, &AdmissionDelay{Until: q.StartedAt.Add(24 * time.Hour)}
	}
	q.Used++
	if err := l.owner.write("anonymous-exa-quota.json", q); err != nil {
		return q, l.owner.halt(err)
	}
	return q, nil
}

func exaRequest(input SearchInput) []byte {
	body, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": map[string]any{
		"name": "web_search_exa", "arguments": map[string]any{"query": input.Query, "objective": exaObjective, "numResults": 10},
	}})
	return body
}

type exaResult struct {
	URL     string `json:"url"`
	Title   string `json:"title"`
	Content string `json:"content"`
}
type exaEnvelope struct {
	Profile      string          `json:"_bizdar_exa_profile"`
	MIME         string          `json:"provider_mime"`
	Status       int             `json:"provider_status"`
	Request      json.RawMessage `json:"provider_request"`
	Response     string          `json:"provider_response"`
	Results      []exaResult     `json:"results"`
	Unresponsive []any           `json:"unresponsive_engines"`
}

// Bounds and rejects duplicate JSON keys before typed parsing. Text content is
// opaque; no model output, URLs or instructions are executed by this parser.
func exaJSON(data []byte) error {
	if len(data) > exaBodyLimit || !utf8.Valid(data) {
		return errors.New("invalid bounded MCP JSON")
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.UseNumber()
	tokens := 0
	var value func(int) error
	value = func(depth int) error {
		tokens++
		if depth > 16 || tokens > 20000 {
			return errors.New("MCP JSON exceeds parser bounds")
		}
		token, err := decoder.Token()
		if err != nil {
			return err
		}
		delim, ok := token.(json.Delim)
		if !ok {
			return nil
		}
		switch delim {
		case '{':
			keys := map[string]bool{}
			for decoder.More() {
				k, e := decoder.Token()
				if e != nil {
					return e
				}
				key, ok := k.(string)
				if !ok || keys[key] {
					return errors.New("duplicate MCP key")
				}
				keys[key] = true
				if e = value(depth + 1); e != nil {
					return e
				}
			}
		case '[':
			for decoder.More() {
				if e := value(depth + 1); e != nil {
					return e
				}
			}
		default:
			return errors.New("invalid MCP delimiter")
		}
		_, err = decoder.Token()
		return err
	}
	if err := value(0); err != nil {
		return err
	}
	if _, err := decoder.Token(); err != io.EOF {
		return errors.New("trailing MCP JSON")
	}
	return nil
}

func exaRecords(text string) ([]string, error) {
	// Markdown rules inside opaque page text are not provider record headers.
	// Keep those fragments byte-for-byte in their preceding record. A header-like
	// fragment is still parsed strictly below, including malformed/truncated ones.
	var current strings.Builder
	blocks := []string{}
	for index, fragment := range strings.Split(text, "\n---\n") {
		trimmed := strings.TrimSpace(fragment)
		if trimmed == "" {
			return nil, errors.New("MCP result fragment is empty")
		}
		lower := strings.ToLower(trimmed)
		header := strings.HasPrefix(lower, "title:") || strings.HasPrefix(lower, "url:")
		if index > 0 && header {
			blocks = append(blocks, current.String())
			current.Reset()
		} else if index > 0 {
			current.WriteString("\n---\n")
		}
		current.WriteString(fragment)
	}
	return append(blocks, current.String()), nil
}

func exaResults(body []byte, contentType string) ([]exaResult, error) {
	if len(body) > exaBodyLimit || !utf8.Valid(body) {
		return nil, errors.New("MCP response exceeds bounds")
	}
	payload := string(body)
	if contentType == "text/event-stream" {
		events := []string{}
		fields := []string{}
		flush := func() {
			if len(fields) > 0 {
				events = append(events, strings.Join(fields, "\n"))
				fields = nil
			}
		}
		for _, line := range strings.Split(payload, "\n") {
			line = strings.TrimSuffix(line, "\r")
			if line == "" {
				flush()
			} else if strings.HasPrefix(line, "data:") {
				fields = append(fields, strings.TrimPrefix(strings.TrimPrefix(line, "data:"), " "))
			}
		}
		flush()
		if len(events) != 1 {
			return nil, errors.New("MCP response is incomplete or has multiple events")
		}
		payload = events[0]
	} else if contentType != "application/json" {
		return nil, errors.New("unsupported MCP MIME type")
	}
	if err := exaJSON([]byte(payload)); err != nil {
		return nil, err
	}
	var reply struct {
		JSONRPC string          `json:"jsonrpc"`
		ID      int             `json:"id"`
		Error   json.RawMessage `json:"error"`
		Result  *struct {
			IsError bool `json:"isError"`
			Content []struct {
				Type string `json:"type"`
				Text string `json:"text"`
			} `json:"content"`
		} `json:"result"`
	}
	if err := json.Unmarshal([]byte(payload), &reply); err != nil {
		return nil, err
	}
	if reply.JSONRPC != "2.0" || reply.ID != 1 {
		return nil, errors.New("MCP response identity differs")
	}
	if (len(reply.Error) > 0 && string(reply.Error) != "null") || (reply.Result != nil && reply.Result.IsError) {
		lower := strings.ToLower(payload)
		if strings.Contains(lower, "rate limit") || strings.Contains(lower, "too many requests") {
			return nil, errExaRateLimit
		}
		return nil, errors.New("MCP search tool unavailable")
	}
	if reply.Result == nil || len(reply.Result.Content) == 0 || len(reply.Result.Content) > 20 {
		return nil, errors.New("MCP result unavailable")
	}
	results := []exaResult{}
	for _, item := range reply.Result.Content {
		if item.Type != "text" || strings.TrimSpace(item.Text) == "" {
			return nil, errors.New("unsupported MCP result content")
		}
		blocks, err := exaRecords(item.Text)
		if err != nil {
			return nil, err
		}
		for _, block := range blocks {
			lines := strings.SplitN(strings.TrimSpace(block), "\n", 3)
			if len(lines) < 2 || !strings.HasPrefix(lines[0], "Title: ") || !strings.HasPrefix(lines[1], "URL: ") {
				return nil, errors.New("MCP result format differs")
			}
			title, url := strings.TrimPrefix(lines[0], "Title: "), strings.TrimPrefix(lines[1], "URL: ")
			if len(url) > 4096 || url == "" || len(title) > 4096 {
				return nil, errors.New("MCP result metadata exceeds bounds")
			}
			content := ""
			if len(lines) == 3 {
				content = lines[2]
			}
			results = append(results, exaResult{URL: url, Title: title, Content: content})
			if len(results) > 100 {
				return nil, errors.New("MCP result count exceeds bounds")
			}
		}
	}
	return results, nil
}

func exaArtifact(input SearchInput, body []byte, contentType string, status int) ([]byte, error) {
	results, err := exaResults(body, contentType)
	envelope := exaEnvelope{Profile: exaProfile, MIME: contentType, Status: status, Request: exaRequest(input), Response: string(body), Results: results, Unresponsive: []any{}}
	encoded, encodeErr := json.Marshal(envelope)
	if encodeErr != nil || len(encoded) > 2<<20 {
		return nil, errors.New("MCP replay artifact exceeds bounds")
	}
	return encoded, err
}

func replayExa(saved SearchReport, input SearchInput, body []byte) error {
	if input.Version != ExaInputVersion || len(input.Engines) != 1 || input.Engines[0] != "exa" {
		return errors.New("MCP replay request differs")
	}
	var envelope exaEnvelope
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&envelope) != nil || decoder.Decode(new(any)) != io.EOF || envelope.Profile != exaProfile || envelope.Status != 200 || !bytes.Equal(envelope.Request, exaRequest(input)) {
		return errors.New("MCP replay envelope differs")
	}
	encoded, err := exaArtifact(input, []byte(envelope.Response), envelope.MIME, envelope.Status)
	if err != nil || !bytes.Equal(encoded, body) {
		return errors.New("MCP replay does not reproduce original response")
	}
	return nil
}

func searchExa(ctx context.Context, input SearchInput, budget string, ledger Ledger, store *platform.ArtifactStore, admission *SharedAdmission, transport http.RoundTripper) (result SearchReport, err error) {
	if err = input.Validate(); err != nil {
		return result, err
	}
	if input.Version != ExaInputVersion || ledger == nil || store == nil || admission == nil || budget == "" {
		return result, errors.New("MCP search requires admission, ledger and storage")
	}
	if err = store.CheckCapacity(8 << 20); err != nil {
		return result, err
	}
	ctx, cancel := context.WithTimeout(ctx, 22*time.Second)
	defer cancel()
	lease, err := admission.Acquire(ctx, exaHost)
	if err != nil {
		return result, err
	}
	defer func() { err = errors.Join(err, lease.Release()) }()
	quota, err := lease.useExaQuota(time.Now().UTC())
	if err != nil {
		var delay *AdmissionDelay
		if errors.As(err, &delay) {
			err = errors.Join(err, lease.Backoff(delay.Until))
		}
		return result, err
	}
	id := uuid()
	if err = ledger.Reserve(ctx, platform.BudgetReservation{SchemaVersion: "1.0", ReservationID: id, BudgetID: budget, RequestAllowance: 1, ByteAllowance: exaAllowance, Accounting: "conservative", Extensions: map[string]any{
		"acquisition.kind": "metasearch", "acquisition.engines": input.Engines, "acquisition.upstream_wire_bytes_known": false, "acquisition.search_profile": exaProfile, "acquisition.exa_quota_start": quota.StartedAt, "acquisition.exa_quota_ordinal": quota.Used, "acquisition.exa_quota_limit": exaDailyLimit,
	}}); err != nil {
		return result, err
	}
	result.ReservationID = id
	if transport == nil {
		native := &http.Transport{Proxy: nil, DialContext: publicDial, DisableCompression: true, DisableKeepAlives: true, MaxConnsPerHost: 1, MaxResponseHeaderBytes: 64 << 10, TLSHandshakeTimeout: 10 * time.Second, ResponseHeaderTimeout: 20 * time.Second}
		defer native.CloseIdleConnections()
		transport = native
	}
	client := &http.Client{Transport: transport, Timeout: 20 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	request, _ := http.NewRequestWithContext(ctx, http.MethodPost, exaOrigin+"/mcp", bytes.NewReader(exaRequest(input)))
	request.Header.Set("Accept", "application/json, text/event-stream")
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("MCP-Protocol-Version", "2025-03-26")
	lease.markDispatched()
	response, err := client.Do(request)
	if err != nil {
		return result, errors.New("MCP transport unavailable; allowance retained")
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, exaBodyLimit+1))
	if err != nil || len(body) > exaBodyLimit {
		return result, errors.New("MCP response incomplete or exceeds bound; allowance retained")
	}
	lease.markComplete()
	contentType, _, mimeErr := mime.ParseMediaType(response.Header.Get("Content-Type"))
	if mimeErr != nil {
		contentType = ""
	}
	encoded, parseErr := exaArtifact(input, body, contentType, response.StatusCode)
	if !utf8.Valid(body) {
		// Failed binary/invalid UTF-8 responses must retain their exact bytes,
		// rather than JSON's replacement characters. They cannot be replayed as
		// a captured search envelope or become business evidence.
		encoded = body
	}
	if len(encoded) > 0 {
		result.Artifact, err = store.Put(bytes.NewReader(encoded), 2<<20)
		if err != nil {
			return result, err
		}
	}
	if response.StatusCode == 429 || response.StatusCode == 403 || errors.Is(parseErr, errExaRateLimit) {
		until := time.Now().Add(24 * time.Hour)
		if value, parseErr := http.ParseTime(response.Header.Get("Retry-After")); parseErr == nil && value.After(until) {
			until = value
		}
		if seconds, parseErr := strconv.ParseInt(response.Header.Get("Retry-After"), 10, 64); parseErr == nil && seconds >= 0 && seconds <= int64((1<<63-1)/int64(time.Second)) {
			if value := time.Now().Add(time.Duration(seconds) * time.Second); value.After(until) {
				until = value
			}
		}
		if err = lease.Backoff(until); err != nil {
			return result, err
		}
		return result, errors.New("MCP access held; allowance and rejection receipt retained")
	}
	if response.StatusCode != 200 {
		return result, errors.New("MCP HTTP response unavailable; allowance retained")
	}
	if response.Header.Get("Content-Encoding") != "" {
		return result, errors.New("MCP encoded response unsupported")
	}
	if parseErr != nil {
		return result, parseErr
	}
	candidates, unresponsive, err := parseSearchBody(encoded, 1)
	if err != nil || len(candidates) == 0 {
		return result, errors.New("MCP response has no usable discovery candidate")
	}
	result.Status, result.Version, result.CapturedAt = "captured", ExaSearchVersion, time.Now().UTC()
	result.Candidates, result.UnresponsiveEngines = candidates, unresponsive
	result.ConservativeRequests, result.ConservativeBytes = 1, exaAllowance
	if err = ledger.Settle(ctx, id, 1, exaAllowance); err != nil {
		return result, fmt.Errorf("%w: %w", ErrBudgetSettlement, err)
	}
	return result, nil
}
