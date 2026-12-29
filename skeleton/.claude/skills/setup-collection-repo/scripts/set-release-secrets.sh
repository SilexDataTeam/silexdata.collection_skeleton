#!/usr/bin/env bash
# SPDX-FileCopyrightText: Silex Data Solutions
# SPDX-License-Identifier: Apache-2.0
#
# Store GALAXY_API_KEY as a repository secret for OWNER/REPO without its value
# ever appearing on a command line, in any output, in shell history or in a file.
#
# It is the only release secret: the release pushes as a GitHub App that has no
# private key (see `configure-repo.sh release-app`).
#
# The value is read from the environment variable of the same name if set;
# otherwise, when run from a terminal, it is prompted for with echo off. It
# leaves this script only through the stdin of `gh secret set`, and as an HTTP
# header curl reads from stdin - never as a command-line argument, which any
# user on the machine could read from the process list. `printf` is a shell
# builtin, so piping from it spawns no process carrying the value either.
#
# Usage: bash set-release-secrets.sh OWNER/REPO
set -euo pipefail
set +x # a traced command line would print the secret

repo="${1:?usage: set-release-secrets.sh OWNER/REPO}"

die() {
  echo "error: $*" >&2
  exit 1
}

# Check the operator's own gh login can manage secrets here before asking for
# anything, so nobody types a token only to hit a permission error.
admin=$(gh api "repos/${repo}" --jq .permissions.admin) ||
  die "cannot read ${repo} with your gh login (is it authenticated?)"
[ "$admin" = "true" ] || die "your gh login is not an admin of ${repo}; setting repository secrets needs admin"

obtain() {
  local name="$1" value
  if [ -n "${!name:-}" ]; then
    return 0
  fi
  if [ -t 0 ] && [ -r /dev/tty ]; then
    IFS= read -rs -p "${name}: " value </dev/tty
    printf '\n' >&2
    [ -n "$value" ] || die "no value entered for ${name}"
    printf -v "$name" '%s' "$value"
    value=
    return 0
  fi
  cat >&2 <<MSG
error: ${name} is not set, and there is no terminal to prompt on.
Run this script yourself in a terminal - it prompts with echo off - or first run
  read -rs ${name} && export ${name}
in the shell that launches it. Never paste the value into a chat or a command.
MSG
  exit 1
}

obtain GALAXY_API_KEY

# GALAXY_API_KEY must be a galaxy.ansible.com API token: the release publishes
# there, and a Red Hat Automation Hub (SSO) token is rejected with 401 only at
# publish time, after the release commit and tag are already pushed.
galaxy_get() {
  printf 'Authorization: Token %s\n' "$GALAXY_API_KEY" |
    curl --silent --show-error --fail -H @- "https://galaxy.ansible.com/api/_ui/v1/$1"
}
me=$(galaxy_get me/ 2>/dev/null) ||
  die "galaxy.ansible.com rejected GALAXY_API_KEY. It must be a galaxy.ansible.com API token (Collections > API token management there), not a Red Hat Automation Hub token."
galaxy_login=$(printf '%s' "$me" | python3 -c 'import json, sys; print(json.load(sys.stdin)["username"])')
if [ -f galaxy.yml ]; then
  namespace=$(sed -n 's/^namespace:[[:space:]]*//p' galaxy.yml | tr -d "'\"" | head -n1)
  mine=$(galaxy_get "my-namespaces/?limit=1000" 2>/dev/null) ||
    die "could not list the Galaxy namespaces ${galaxy_login} can upload to"
  namespaces=$(printf '%s' "$mine" | python3 -c 'import json, sys; print(" ".join(n["name"] for n in json.load(sys.stdin)["data"]))')
  case " ${namespaces} " in
  *" ${namespace} "*) ;;
  *) die "GALAXY_API_KEY (Galaxy user ${galaxy_login}) cannot upload to the '${namespace}' namespace" ;;
  esac
fi

printf '%s' "$GALAXY_API_KEY" | gh secret set GALAXY_API_KEY --repo "$repo"
GALAXY_API_KEY=

echo
echo "GALAXY_API_KEY acts as Galaxy user: ${galaxy_login}"
echo "Next: bash configure-repo.sh release-app ${repo}"
echo "If you exported the value in your shell, run 'unset GALAXY_API_KEY'."
