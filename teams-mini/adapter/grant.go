package main

// City-write grants for a write-auth-hardened city.
//
// A city whose gc API runs with write-auth turned on refuses every mutation
// under /v0/city/{city} that lacks an X-GC-City-Write grant: a single-use,
// request-bound token signed by a trusted authority that gc itself never
// holds the key for. The adapter's two gc writes (adapter registration and
// each inbound message) are such mutations.
//
// gc's own CLI mints these through a context's grant_command, and the
// adapter speaks the same exec contract (gascity.dev/city-write-grant/v1),
// so the command an operator already uses for gc works here unchanged:
// TEAMS_MINI_GRANT_COMMAND is run through `sh -c` once per gc write, with
// the request binding as JSON in GC_GRANT_INFO (env only, never argv), and
// prints the token on stdout. The reference minter is gc's gc-write-mint;
// a command that asks an operator's own signing service works just as well.
//
// With TEAMS_MINI_GRANT_COMMAND unset nothing changes: no command runs and
// no header is sent, which is what a city without write-auth expects.

import (
	"bytes"
	"context"
	"crypto/ed25519"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"os/exec"
	"strings"
)

const (
	// grantContractVersion is the version of gc's grant exec contract,
	// echoed to the command so it can branch on the schema it expects.
	grantContractVersion = "gascity.dev/city-write-grant/v1"

	// grantAudience is the audience gc's own client asks for and its
	// reference minter stamps.
	grantAudience = "gc-city-write"

	grantInfoEnv = "GC_GRANT_INFO"
	grantHeader  = "X-GC-City-Write"
)

// grantInfo is the request binding handed to the grant command, field for
// field the JSON gc's own client hands a context's grant_command.
type grantInfo struct {
	Version        string `json:"version"`
	Aud            string `json:"aud"`
	City           string `json:"city"`
	Method         string `json:"method"`
	Path           string `json:"path"`
	CanonicalQuery string `json:"canonical_query"`
	BodySHA256     string `json:"body_sha256"`
	ReqDigest      string `json:"req_digest"`
}

// newGrantInfo builds the binding for one request. path is the decoded
// request path and rawQuery the raw query, the same values gc's write gate
// reads off the request it receives.
func newGrantInfo(city, method, path, rawQuery string, body []byte) grantInfo {
	sum := sha256.Sum256(body)
	bodyHash := hex.EncodeToString(sum[:])
	return grantInfo{
		Version:        grantContractVersion,
		Aud:            grantAudience,
		City:           city,
		Method:         method,
		Path:           path,
		CanonicalQuery: rawQuery,
		BodySHA256:     bodyHash,
		ReqDigest:      reqDigest(method, path, rawQuery, bodyHash),
	}
}

// reqDigest is gc's request binding: the lowercase hex SHA-256 of
//
//	method "\n" path [ "\n" canonicalQuery ] "\n" hex(sha256(body))
//
// The query line is present only when the request carries one. It must stay
// byte-identical to gc's citywriteauth.ReqDigestFromBodyHash, which both the
// minter and the write gate recompute.
func reqDigest(method, path, rawQuery, bodyHashHex string) string {
	preimage := method + "\n" + path
	if q := canonicalQuery(rawQuery); q != "" {
		preimage += "\n" + q
	}
	preimage += "\n" + bodyHashHex
	sum := sha256.Sum256([]byte(preimage))
	return hex.EncodeToString(sum[:])
}

// canonicalQuery is the order-independent form of a raw query, falling back
// to the raw bytes for a query that does not parse (as gc does).
func canonicalQuery(rawQuery string) string {
	if rawQuery == "" {
		return ""
	}
	values, err := url.ParseQuery(rawQuery)
	if err != nil {
		return rawQuery
	}
	return values.Encode()
}

// mintGrant runs the grant command for one request binding and returns the
// token it printed. ctx bounds the run. A grant is single-use, so there is
// no cache: every gc write, retries included, mints a fresh one.
func mintGrant(ctx context.Context, command string, info grantInfo) (string, error) {
	payload, err := json.Marshal(info)
	if err != nil {
		return "", fmt.Errorf("encode grant info: %w", err)
	}
	cmd := exec.CommandContext(ctx, "sh", "-c", command)
	cmd.Env = append(envWithoutRequestInfo(os.Environ()), grantInfoEnv+"="+string(payload))
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	out, err := cmd.Output()
	if err != nil {
		msg := strings.TrimSpace(stderr.String())
		if len(msg) > 512 {
			msg = msg[:512] + "…"
		}
		if msg != "" {
			return "", fmt.Errorf("grant command: %w: %s", err, msg)
		}
		return "", fmt.Errorf("grant command: %w", err)
	}
	token := strings.TrimSpace(string(out))
	if err := checkGrantShape(token); err != nil {
		return "", err
	}
	return token, nil
}

// envWithoutRequestInfo drops any inherited GC_*_INFO variable, so the grant
// command (and anything it starts) never sees a stale request binding from
// the environment the adapter was launched in.
func envWithoutRequestInfo(env []string) []string {
	out := make([]string, 0, len(env))
	for _, kv := range env {
		key, _, _ := strings.Cut(kv, "=")
		if strings.HasPrefix(key, "GC_") && strings.HasSuffix(key, "_INFO") {
			continue
		}
		out = append(out, kv)
	}
	return out
}

// checkGrantShape rejects output that cannot be a grant: anything but
// base64url(payload) "." base64url(ed25519 signature). It cannot tell a good
// grant from a forged one (only gc holds the verifying key); it catches a
// command that printed an error or a truncated token, so the failure names
// the command instead of surfacing later as an opaque 403 from gc.
func checkGrantShape(token string) error {
	payload, sig, ok := strings.Cut(token, ".")
	if !ok || payload == "" || sig == "" {
		return errors.New("grant command printed something that is not a grant token")
	}
	if _, err := base64.RawURLEncoding.DecodeString(payload); err != nil {
		return fmt.Errorf("grant token payload is not base64url: %w", err)
	}
	sigBytes, err := base64.RawURLEncoding.DecodeString(sig)
	if err != nil {
		return fmt.Errorf("grant token signature is not base64url: %w", err)
	}
	if len(sigBytes) != ed25519.SignatureSize {
		return fmt.Errorf("grant token signature is %d bytes, want %d", len(sigBytes), ed25519.SignatureSize)
	}
	return nil
}
