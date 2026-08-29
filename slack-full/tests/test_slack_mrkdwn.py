"""Tests for the accidental-mrkdwn guard (gp-o42).

The repro: a summary post contained "~$40.5k → *~$12.5k …*" (the sums are
made up) — tildes meaning "approximately" — and Slack's mrkdwn paired them
into strikethrough across half the message.
Slack has no escape sequence for formatting characters, so the guard
substitutes U+223C TILDE OPERATOR for any tilde that could pair
accidentally, while leaving deliberate ~word~ strikethrough, code spans,
lone tildes, and all other formatting untouched.
"""

from __future__ import annotations

import pathlib
import sys

PACK_DIR = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS_DIR = PACK_DIR / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import slack_mrkdwn  # noqa: E402

guard = slack_mrkdwn.escape_accidental_mrkdwn
SUB = slack_mrkdwn.TILDE_SUBSTITUTE


# The shape of the line that struck through in the wild, with made-up sums.
REPRO_LINE = "• Example total: ~$40.5k → *~$12.5k left on Jun 30* from a $53k start."

# A longer body of the same shape. Its words and sums are made up.
REPRO_BODY = "\n".join([
    "Example sums (May 1 → Jun 30 = 61 days ≈ 2 months):",
    "• Rent $4k/mo + Tools $3k/mo + Snacks $1.1k/mo = $8.1k/mo × 2 ≈ $16.2k",
    "• Example team: $20k one-time (covers them to 6/30)",
    REPRO_LINE,
    "",
    "If your $53k doesn't already include that grant, landing it puts you at *~$62.5k on Jun 30*.",
    "1. *Your final $10k step* — the no-grant branch goes NEGATIVE (~-$2.5k).",
    "4. Small: the example tool needs renewing by ~6/2; two example trips.",
    "The example team needs more (~$11k/mo at the example rate), so the whole rate becomes ~$19k/mo.",
])


def test_repro_line_has_no_pairable_tildes() -> None:
    out = guard(REPRO_LINE)
    assert "~" not in out  # both approximately-tildes neutralized
    assert out == REPRO_LINE.replace("~", SUB)
    # Intentional bold on the same line is untouched.
    assert "*~$12.5k left on Jun 30*".replace("~", SUB) in out


def test_repro_body_no_line_can_strike() -> None:
    out = guard(REPRO_BODY)
    # No line retains two ASCII tildes, so Slack can never pair one.
    assert all(line.count("~") < 2 for line in out.splitlines())
    # Nothing else changed: restoring the tildes reproduces the input.
    assert out.replace(SUB, "~") == REPRO_BODY


def test_lone_tilde_lines_keep_their_ascii_byte() -> None:
    for text in (
        "the no-grant branch goes NEGATIVE (~-$2.5k). This is the number.",
        "the example tool needs renewing by ~6/2 at the latest",
        "cd ~/repo and run make",
        "the example ends ~June",
    ):
        assert guard(text) == text


def test_deliberate_strikethrough_is_preserved() -> None:
    assert guard("that idea is ~dead~ revived") == "that idea is ~dead~ revived"
    assert guard("~all of this~ was wrong") == "~all of this~ was wrong"
    # Two deliberate strikes on one line both survive.
    assert guard("~old~ new and ~stale~ fresh") == "~old~ new and ~stale~ fresh"


def test_approximately_tilde_never_opens_a_pair() -> None:
    # Currency, signed, decimal, and plain-digit forms (two per line so
    # pairing is possible and the guard must engage).
    assert guard("~$40.5k out, ~$12.5k left") == \
        f"{SUB}$40.5k out, {SUB}$12.5k left"
    assert guard("~-$2.5k versus ~+$2k") == f"{SUB}-$2.5k versus {SUB}+$2k"
    assert guard("~.5 days or ~2 weeks") == f"{SUB}.5 days or {SUB}2 weeks"
    assert guard("~5k€ and ~£3k") == f"{SUB}5k€ and {SUB}£3k"


def test_accidental_pair_with_deliberate_neighbor() -> None:
    # The approximately-tilde is neutralized; the deliberate pair stands.
    assert guard("~$5k budget, ~overspent~ fixed") == \
        f"{SUB}$5k budget, ~overspent~ fixed"


def test_code_spans_are_untouched() -> None:
    inline = "run `diff ~/a ~/b` then `x ~ y`"
    assert guard(inline) == inline
    fenced = "before ~$1 and ~$2\n```\n~$40.5k ~$12.5k\ncd ~/repo\n```\nafter"
    out = guard(fenced)
    assert "```\n~$40.5k ~$12.5k\ncd ~/repo\n```" in out
    assert out.startswith(f"before {SUB}$1 and {SUB}$2")


def test_other_formatting_is_untouched() -> None:
    text = "*bold* _italic_ `code` • bullet\n> quote with snake_case_name"
    assert guard(text) == text


def test_idempotent_and_cheap_on_tilde_free_text() -> None:
    text = "plain message, *bold*, no tildes"
    assert guard(text) is text
    once = guard(REPRO_BODY)
    assert guard(once) == once


def test_unclosed_fence_still_guards_outside_text() -> None:
    text = "~$1 vs ~$2\n```unterminated\n~$3 ~$4"
    out = guard(text)
    # The unclosed fence is not a code span; everything is guarded.
    assert out.splitlines()[0] == f"{SUB}$1 vs {SUB}$2"


# --- gp-ios (pc_7fe644e666a6): CJK + curly-quote bodies -----------------------
#
# A reply-current send failed once with non-JSON output right after the
# gp-o42 guard rolled, on a body carrying CJK and curly quotes. The guard
# was suspected; these pin that it handles such bodies without raising,
# idempotently, and without touching non-ASCII tilde lookalikes.

def test_cjk_and_curly_quotes_pass_through_unharmed() -> None:
    text = "项目进展顺利，“预算约~$40.5k” 和 ‘约~$12.5k’ 的估算已经更新。"
    out = guard(text)
    # Approximately-tildes before currency are neutralized; every CJK
    # and curly-quote codepoint survives byte-for-byte.
    assert out == text.replace("~", SUB)
    assert guard(out) == out


def test_fullwidth_tilde_and_wave_dash_are_never_touched() -> None:
    # U+FF5E FULLWIDTH TILDE and U+301C WAVE DASH are common in CJK text
    # and are NOT Slack mrkdwn delimiters — the guard must leave them.
    text = "大概～五点〜六点之间，范围～很宽〜。"
    assert guard(text) is text


def test_mixed_cjk_deliberate_strikethrough_survives() -> None:
    text = "旧计划 ~已取消~ 新计划照常。"
    assert guard(text) == text


def test_long_cjk_body_with_scattered_tildes_does_not_raise() -> None:
    line = "预算~50k，进度“正常”，备注〜～ ~x~ 结束。"
    body = "\n".join(line for _ in range(500))
    out = guard(body)
    assert guard(out) == out
