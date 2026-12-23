package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

// publishFixture wires handlePublish to a fake Bot Framework.
type publishFixture struct {
	bf    *fakeBotFramework
	cfg   config
	convs *conversationTable
	h     http.HandlerFunc
}

func newPublishFixture(t *testing.T) *publishFixture {
	t.Helper()
	bf := newFakeBotFramework(t)
	cfg := testConfig("http://127.0.0.1:1")
	cfg.appPassword = "pw"
	cfg.appType = "multi-tenant"
	cfg.loginBase = bf.srv.URL
	convs := newConversationTable("")
	// Registered directly, as a verified inbound would have (httptest is
	// plain http and validServiceURL insists on https).
	convs.remember("conv-1", bf.srv.URL+"/emea/")
	return &publishFixture{bf: bf, cfg: cfg, convs: convs, h: handlePublish(cfg, convs, newTokenSource(cfg))}
}

func (f *publishFixture) publish(t *testing.T, body string) (int, publishReceipt) {
	t.Helper()
	rec := httptest.NewRecorder()
	f.h(rec, httptest.NewRequest(http.MethodPost, "/publish", strings.NewReader(body)))
	var receipt publishReceipt
	if rec.Code == http.StatusOK {
		if err := json.Unmarshal(rec.Body.Bytes(), &receipt); err != nil {
			t.Fatalf("receipt is not JSON: %v (%s)", err, rec.Body.String())
		}
	}
	return rec.Code, receipt
}

func (f *publishFixture) postCount() int {
	f.bf.mu.Lock()
	defer f.bf.mu.Unlock()
	return len(f.bf.posts)
}

// gcPublishBody is the shape gc's extmsg HTTP adapter POSTs to /publish.
func gcPublishBody(conv, provider, account, text, replyTo string) string {
	b, _ := json.Marshal(map[string]any{
		"session_id": "s-1",
		"conversation": map[string]any{
			"scope_id": "mycity", "provider": provider, "account_id": account,
			"conversation_id": conv, "kind": "room",
		},
		"text":                text,
		"reply_to_message_id": replyTo,
		"idempotency_key":     "k-1",
	})
	return string(b)
}

func TestPublishDelivers(t *testing.T) {
	f := newPublishFixture(t)
	code, r := f.publish(t, gcPublishBody("conv-1", "teams", "tenant-1", "build is green", "act-7"))
	if code != http.StatusOK || !r.Delivered || r.MessageID != "act-99" || r.FailureKind != "" {
		t.Fatalf("code=%d receipt=%+v", code, r)
	}
	if r.Conversation.ConversationID != "conv-1" || r.Conversation.Provider != "teams" || r.Conversation.AccountID != "tenant-1" {
		t.Fatalf("receipt must echo the conversation: %+v", r.Conversation)
	}
	f.bf.mu.Lock()
	defer f.bf.mu.Unlock()
	p := f.bf.posts[len(f.bf.posts)-1]
	if p.path != "/emea/v3/conversations/conv-1/activities/act-7" {
		t.Errorf("path = %q, want a reply to act-7", p.path)
	}
	if p.body["text"] != "build is green" || p.body["replyToId"] != "act-7" || p.auth != "Bearer tok-1" {
		t.Errorf("posted %v auth=%q", p.body, p.auth)
	}
}

func TestPublishNewMessageWithoutReplyTo(t *testing.T) {
	f := newPublishFixture(t)
	code, r := f.publish(t, gcPublishBody("conv-1", "teams", "tenant-1", "hello", ""))
	if code != http.StatusOK || !r.Delivered {
		t.Fatalf("code=%d receipt=%+v", code, r)
	}
	f.bf.mu.Lock()
	defer f.bf.mu.Unlock()
	if p := f.bf.posts[len(f.bf.posts)-1]; p.path != "/emea/v3/conversations/conv-1/activities" {
		t.Errorf("path = %q", p.path)
	}
}

func TestPublishRefusesWithoutPosting(t *testing.T) {
	for _, tc := range []struct{ name, body string }{
		{"another provider", gcPublishBody("conv-1", "slack", "tenant-1", "x", "")},
		{"another tenant", gcPublishBody("conv-1", "teams", "tenant-2", "x", "")},
		{"no conversation", gcPublishBody("", "teams", "tenant-1", "x", "")},
		{"no text", gcPublishBody("conv-1", "teams", "tenant-1", "  ", "")},
		{"text too long", gcPublishBody("conv-1", "teams", "tenant-1", strings.Repeat("x", teamsMaxMessageLength+1), "")},
		{"conversation not seen since start", gcPublishBody("conv-never", "teams", "tenant-1", "x", "")},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := newPublishFixture(t)
			code, r := f.publish(t, tc.body)
			if code != http.StatusOK || r.Delivered || r.FailureKind != failurePermanent {
				t.Fatalf("code=%d receipt=%+v, want delivered=false failure_kind=permanent", code, r)
			}
			if n := f.postCount(); n != 0 {
				t.Fatalf("%d posts reached Teams", n)
			}
		})
	}
}

func TestPublishBadJSON(t *testing.T) {
	f := newPublishFixture(t)
	if code, _ := f.publish(t, "not json"); code != http.StatusBadRequest {
		t.Fatalf("code=%d, want 400", code)
	}
}

func TestPublishMapsBotFrameworkFailures(t *testing.T) {
	for status, want := range map[int]string{
		http.StatusUnauthorized:        failureAuth,
		http.StatusForbidden:           failureAuth,
		http.StatusNotFound:            failureNotFound,
		http.StatusTooManyRequests:     failureRateLimited,
		http.StatusBadRequest:          failurePermanent,
		http.StatusInternalServerError: failureTransient,
		http.StatusBadGateway:          failureTransient,
	} {
		f := newPublishFixture(t)
		failing := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
			w.WriteHeader(status)
			_, _ = w.Write([]byte(`{"error":{"code":"x","message":"y"}}`))
		}))
		f.convs.remember("conv-err", failing.URL+"/emea/")
		code, r := f.publish(t, gcPublishBody("conv-err", "teams", "tenant-1", "x", ""))
		failing.Close()
		if code != http.StatusOK || r.Delivered || r.FailureKind != want {
			t.Errorf("bot framework %d: code=%d receipt=%+v, want failure_kind=%s", status, code, r, want)
		}
	}
}

func TestPublishUnreachableBotFrameworkIsTransient(t *testing.T) {
	f := newPublishFixture(t)
	gone := httptest.NewServer(http.NotFoundHandler())
	gone.Close()
	f.convs.remember("conv-gone", gone.URL+"/emea/")
	_, r := f.publish(t, gcPublishBody("conv-gone", "teams", "tenant-1", "x", ""))
	if r.Delivered || r.FailureKind != failureTransient {
		t.Fatalf("receipt=%+v, want transient", r)
	}
}

func TestPublishBadCredentialsIsAuth(t *testing.T) {
	f := newPublishFixture(t)
	bad := f.cfg
	bad.appPassword = "wrong"
	h := handlePublish(bad, f.convs, newTokenSource(bad))
	rec := httptest.NewRecorder()
	h(rec, httptest.NewRequest(http.MethodPost, "/publish",
		strings.NewReader(gcPublishBody("conv-1", "teams", "tenant-1", "x", ""))))
	var r publishReceipt
	_ = json.Unmarshal(rec.Body.Bytes(), &r)
	if rec.Code != http.StatusOK || r.Delivered || r.FailureKind != failureAuth {
		t.Fatalf("code=%d receipt=%+v, want failure_kind=auth", rec.Code, r)
	}
}

func TestChildConversationIsNotImplemented(t *testing.T) {
	rec := httptest.NewRecorder()
	handleChildConversation(rec, httptest.NewRequest(http.MethodPost, "/child-conversation", strings.NewReader(`{}`)))
	if rec.Code != http.StatusNotImplemented || !strings.Contains(rec.Body.String(), "child conversations") {
		t.Fatalf("code=%d body=%s", rec.Code, rec.Body.String())
	}
}
