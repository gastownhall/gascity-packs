package main

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

// TestReqDigestMatchesGC pins reqDigest to values computed by gc's own
// citywriteauth.ReqDigest. If these drift, every grant the adapter asks
// for would be refused by the minter or by gc's write gate.
func TestReqDigestMatchesGC(t *testing.T) {
	hash := func(b []byte) string {
		sum := sha256.Sum256(b)
		return hex.EncodeToString(sum[:])
	}
	body := []byte(`{"message":{"text":"hi"}}`)
	for _, tc := range []struct {
		method, path, query string
		body                []byte
		want                string
	}{
		{"POST", "/v0/city/mycity/extmsg/inbound", "", body,
			"539f4409366a440fdc31a0567ecf3c1344a99aca86cc8c568b21a5a979c32213"},
		{"DELETE", "/v0/city/mycity/workflow/w1", "b=2&a=1", body,
			"46bf442aa8a4cfd964a10a4906cedc385c7d7d214949bf0bf352ab2784670656"},
		{"POST", "/v0/city/my city/extmsg/adapters", "", []byte{},
			"0ed9aa80edefdd34516170af4ba7ce3de8b672c7e274b6ce4c445d8212310b19"},
	} {
		if got := reqDigest(tc.method, tc.path, tc.query, hash(tc.body)); got != tc.want {
			t.Errorf("%s %s?%s: got %s, want %s", tc.method, tc.path, tc.query, got, tc.want)
		}
	}
}

// fakeGrantToken is shaped like a real grant: base64url payload "." a
// base64url 64-byte signature.
var fakeGrantToken = base64.RawURLEncoding.EncodeToString([]byte(`{"jti":"j1"}`)) + "." +
	base64.RawURLEncoding.EncodeToString(make([]byte, 64))

// writeScript writes an executable shell script into dir and returns a
// command string that runs it.
func writeScript(t *testing.T, dir, name, body string) string {
	t.Helper()
	path := filepath.Join(dir, name)
	if err := os.WriteFile(path, []byte("#!/bin/sh\n"+body), 0o700); err != nil {
		t.Fatal(err)
	}
	return "'" + path + "'"
}

// grantGC is a stub gc API that records each write and its grant header.
type grantGC struct {
	mu     sync.Mutex
	calls  int
	path   string
	grant  string
	body   []byte
	srv    *httptest.Server
	status int
}

func newGrantGC(t *testing.T) *grantGC {
	t.Helper()
	g := &grantGC{status: http.StatusAccepted}
	g.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		body, _ := io.ReadAll(r.Body)
		g.mu.Lock()
		g.calls++
		g.path = r.URL.Path
		g.grant = r.Header.Get(grantHeader)
		g.body = body
		status := g.status
		g.mu.Unlock()
		w.WriteHeader(status)
	}))
	t.Cleanup(g.srv.Close)
	return g
}

func inboundForGrantTest() externalInboundMessage {
	return externalInboundMessage{
		ProviderMessageID: "1700000000001",
		Conversation:      conversationRef{ScopeID: "mycity", Provider: "teams", AccountID: "tenant-1", ConversationID: "conv-1", Kind: "room"},
		Actor:             externalActor{ID: "29:user", DisplayName: "Ada"},
		Text:              "hello",
		ExplicitTarget:    "mayor",
		ReceivedAt:        time.Date(2026, 12, 3, 9, 0, 0, 0, time.UTC),
	}
}

func TestGCWritesCarryAGrant(t *testing.T) {
	dir := t.TempDir()
	infoFile := filepath.Join(dir, "info.json")
	staleFile := filepath.Join(dir, "stale")
	cmd := writeScript(t, dir, "mint.sh",
		`printf '%s' "$GC_GRANT_INFO" > '`+infoFile+`'
printf '%s' "${GC_STALE_INFO-unset}" > '`+staleFile+`'
printf '%s\n' '`+fakeGrantToken+`'
`)
	// A GC_*_INFO variable in the adapter's own environment must not reach
	// the grant command.
	t.Setenv("GC_STALE_INFO", "left over from whoever started the adapter")

	gc := newGrantGC(t)
	cfg := testConfig(gc.srv.URL)
	cfg.grantCommand = cmd

	if err := postInbound(context.Background(), cfg, inboundForGrantTest()); err != nil {
		t.Fatal(err)
	}

	gc.mu.Lock()
	defer gc.mu.Unlock()
	if gc.grant != fakeGrantToken {
		t.Fatalf("X-GC-City-Write = %q, want the minted token", gc.grant)
	}
	raw, err := os.ReadFile(infoFile)
	if err != nil {
		t.Fatal(err)
	}
	var info grantInfo
	if err := json.Unmarshal(raw, &info); err != nil {
		t.Fatalf("GC_GRANT_INFO is not JSON: %v (%s)", err, raw)
	}
	sum := sha256.Sum256(gc.body)
	bodyHash := hex.EncodeToString(sum[:])
	want := grantInfo{
		Version:    "gascity.dev/city-write-grant/v1",
		Aud:        "gc-city-write",
		City:       "mycity",
		Method:     "POST",
		Path:       "/v0/city/mycity/extmsg/inbound",
		BodySHA256: bodyHash,
		ReqDigest:  reqDigest("POST", "/v0/city/mycity/extmsg/inbound", "", bodyHash),
	}
	if info != want {
		t.Fatalf("grant info\n got %+v\nwant %+v", info, want)
	}
	if gc.path != want.Path {
		t.Fatalf("request went to %q, grant was bound to %q", gc.path, want.Path)
	}
	if stale, _ := os.ReadFile(staleFile); string(stale) != "unset" {
		t.Fatalf("grant command saw GC_STALE_INFO=%q; inherited GC_*_INFO must be stripped", stale)
	}
}

func TestEachWriteMintsAFreshGrant(t *testing.T) {
	dir := t.TempDir()
	counter := filepath.Join(dir, "n")
	cmd := writeScript(t, dir, "mint.sh",
		`echo x >> '`+counter+`'
printf '%s\n' '`+fakeGrantToken+`'
`)
	gc := newGrantGC(t)
	cfg := testConfig(gc.srv.URL)
	cfg.grantCommand = cmd
	cfg.internalCallbackURL = "http://127.0.0.1:8778"
	if err := registerAdapter(context.Background(), cfg); err != nil {
		t.Fatal(err)
	}
	if err := postInbound(context.Background(), cfg, inboundForGrantTest()); err != nil {
		t.Fatal(err)
	}
	if err := postInbound(context.Background(), cfg, inboundForGrantTest()); err != nil {
		t.Fatal(err)
	}
	raw, _ := os.ReadFile(counter)
	if n := strings.Count(string(raw), "x"); n != 3 {
		t.Fatalf("grant command ran %d times for 3 writes, want 3 (grants are single-use)", n)
	}
}

func TestGrantFailuresStopTheWrite(t *testing.T) {
	for _, tc := range []struct {
		name, script, wantErr string
	}{
		{"command fails", "echo 'no signing key at /keys/city.ed25519' >&2\nexit 3\n", "no signing key"},
		{"prints an error instead of a token", "echo 'error: city mismatch'\n", "not a grant token"},
		{"signature is the wrong size", "echo 'eyJ4IjoxfQ.AAAA'\n", "signature is 3 bytes"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			gc := newGrantGC(t)
			cfg := testConfig(gc.srv.URL)
			cfg.grantCommand = writeScript(t, t.TempDir(), "mint.sh", tc.script)
			err := postInbound(context.Background(), cfg, inboundForGrantTest())
			if err == nil || !strings.Contains(err.Error(), tc.wantErr) {
				t.Fatalf("err = %v, want it to mention %q", err, tc.wantErr)
			}
			gc.mu.Lock()
			defer gc.mu.Unlock()
			if gc.calls != 0 {
				t.Fatalf("gc received %d requests; nothing may be sent without a grant", gc.calls)
			}
		})
	}
}

func TestNoGrantCommandSendsNoGrant(t *testing.T) {
	gc := newGrantGC(t)
	if err := postInbound(context.Background(), testConfig(gc.srv.URL), inboundForGrantTest()); err != nil {
		t.Fatal(err)
	}
	gc.mu.Lock()
	defer gc.mu.Unlock()
	if gc.calls != 1 || gc.grant != "" {
		t.Fatalf("calls=%d grant=%q, want one plain request", gc.calls, gc.grant)
	}
}

func TestGrantCommandFromEnv(t *testing.T) {
	env := map[string]string{
		"TEAMS_APP_ID": "app", "TEAMS_APP_PASSWORD": "pw", "TEAMS_TENANT_ID": "t", "GC_CITY_NAME": "c",
		"TEAMS_MINI_GRANT_COMMAND": "  gc-write-mint --kid k1 --key /k --city c  ",
	}
	cfg, err := loadConfigFromEnv(func(k string) string { return env[k] })
	if err != nil {
		t.Fatal(err)
	}
	if cfg.grantCommand != "gc-write-mint --kid k1 --key /k --city c" {
		t.Fatalf("grantCommand = %q", cfg.grantCommand)
	}
}
