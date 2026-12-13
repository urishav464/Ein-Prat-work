#!/usr/bin/env bash
# PreToolUse guard for Bash — the two rules CLAUDE.md states as prose, enforced.
#   1. Nothing may read or edit secrets.toml (permissions.deny covers Read, not `cat`).
#   2. `git push` may not target main, and may not be forced.
# Exit 2 blocks the call; stderr is shown to Claude as the reason.
input=$(cat)
cmd=$(printf '%s' "$input" | jq -r '.tool_input.command // empty' 2>/dev/null)
[ -z "$cmd" ] && exit 0

# The file as a PATH TOKEN (start of command, after whitespace, a quote, `=`,
# a redirect or a paren) — not as a word in prose. Writing docs that mention
# the file in backticks must stay possible; opening it must not.
if printf '%s' "$cmd" | grep -Eq '(^|[[:space:]"'"'"'=<>(])(\./)?(\.streamlit/)?secrets\.toml'; then
  echo "blocked by .claude/hooks/guard-bash.sh: the command opens the Streamlit secrets file. Secrets live only in Streamlit Secrets; never read, print or edit them here." >&2
  exit 2
fi

# main is empty in THIS repository — all work goes to the working branch — but
# it is the publishing branch of urishav464/mishmar, the site's deploy-only
# repository (its deploy.yml runs from main; the instructor's decision,
# 13.12.2026). So a push to main passes only when its repository is that one:
# named by `git -C <clone>`, or the call's own working folder. A `cd` inside
# the command is not followed — such a push is judged by the call's folder,
# which fails safe (blocked).
publishes_from_main() {
  local dir origin
  dir=$(printf '%s' "$1" | sed -nE 's/^git[[:space:]]+-C[[:space:]]+([^[:space:]]+).*/\1/p' | tr -d "\"'")
  [ -z "$dir" ] && dir=$(printf '%s' "$input" | jq -r '.cwd // empty' 2>/dev/null)
  [ -n "$dir" ] || return 1
  origin=$(git -C "$dir" remote get-url origin 2>/dev/null) || return 1
  printf '%s' "$origin" | grep -Eq '[:/]urishav464/mishmar(\.git)?/?$'
}

# Only an INVOCATION counts: `git push` followed by whitespace or the end of
# the line, and only the arguments on that line are inspected. A commit
# message or a doc line that merely says "`git push` to main" (backtick after
# push) is prose, and must still be commit-able from here. Every invocation in
# the command is judged on its own.
while IFS= read -r pushargs; do
  [ -n "$pushargs" ] || continue
  if printf '%s' "$pushargs" | grep -Eq -- '--force([[:space:]]|$)|(^|[[:space:]])-f([[:space:]]|$)'; then
    echo "blocked by .claude/hooks/guard-bash.sh: no force pushes. Use --force-with-lease only for the merged-PR restart case, and say so." >&2
    exit 2
  fi
  if printf '%s' "$pushargs" | grep -Eq '(^|[[:space:]:/])main([[:space:]]|$)' && ! publishes_from_main "$pushargs"; then
    echo "blocked by .claude/hooks/guard-bash.sh: main is not a deploy branch here — all work goes to claude/mishmer-generator-setup-h5gxqx. (Only urishav464/mishmar publishes from main: push there with git -C <its clone>.)" >&2
    exit 2
  fi
done < <(printf '%s' "$cmd" | grep -Eo 'git([[:space:]]+-C[[:space:]]+[^[:space:]]+)?[[:space:]]+push([[:space:]][^;&|]*|$)')
exit 0
