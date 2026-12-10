#!/usr/bin/env bash
set -euo pipefail

mode="${1:?usage: ci-scan.sh secrets|size <base> [head]}"
base="${2:?base commit}"
head="${3:-HEAD}"
limit=$((10 * 1024 * 1024))
self="scripts/ci-scan.sh"

if ! git cat-file -e "$base" 2>/dev/null; then
    base=$(git rev-parse -q --verify "$head~1^{commit}" || git hash-object -t tree /dev/null)
fi

if [ "$mode" = size ]; then
    bad=0
    while IFS= read -r -d '' path; do
        size=$(git cat-file -s "$head:$path")
        if [ "$size" -gt "$limit" ]; then
            echo "::error file=$path::$path is $size bytes, the limit is 10 MB"
            bad=1
        fi
    done < <(git diff -z --name-only --diff-filter=AMR "$base" "$head")
    [ "$bad" = 0 ] && echo "no files over 10 MB"
    exit "$bad"
fi

[ "$mode" = secrets ] || { echo "unknown mode $mode" >&2; exit 2; }

git diff -U0 --no-color --diff-filter=AMR "$base" "$head" -- . ":(exclude)$self" | perl -ne '
    BEGIN { $bad = 0 }
    sub fake { $_[0] =~ /(.)\1{7}|abcdefgh|fake|example|placeholder|xxxxxx|12345678/i }
    if (/^\+\+\+ b\/(.*)$/) { $file = $1; next }
    if (/^@@ -\S+ \+(\d+)/) { $line = $1; next }
    next unless /^\+/;
    my $text = substr($_, 1);
    my @why;
    push @why, "Discord bot token" if grep { !fake($_) } $text =~ /\b([MNO][A-Za-z0-9_-]{23,27}\.[A-Za-z0-9_-]{6}\.[A-Za-z0-9_-]{27,})\b/g;
    push @why, "GitHub token" if grep { !fake($_) } $text =~ /\b(gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b/g;
    push @why, "private key" if $text =~ /-----BEGIN (RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----/;
    push @why, "LAN address" if $text =~ /\b192\.168\.(?!(?:0|1|10)\.)\d{1,3}\.\d{1,3}\b/;
    push @why, "merge conflict marker" if $text =~ /^(<{7}|>{7})( |$)/;
    if (@why) { print "::error file=${file},line=${line}::" . join(", ", @why) . "\n"; $bad = 1 }
    $line++;
    END { print "nothing found\n" unless $bad; exit $bad }
'
