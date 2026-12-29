#!/bin/bash
set -euo pipefail
main() {
    umask 077
    local dest="${HOME:?}/lightsail"
    if [[ -e "$dest" || -L "$dest" ]]; then
        echo "Existing $dest detected. Nothing changed. Use awsbot for management." >&2
        exit 1
    fi
    if [[ ! -t 0 ]]; then
        echo 'Use an interactive terminal for setup.' >&2
        exit 1
    fi
    local f
    tmp=$(mktemp -d "$HOME/.lightsail-install.XXXXXXXX")
    trap 'rm -rf -- "$tmp"' EXIT
    curl -fsSL --retry 3 https://codeload.github.com/Sadeqesi8/AWS-Lightsail-Bot/tar.gz/refs/heads/main -o "$tmp/source.tar.gz"
    mkdir "$tmp/project"
    tar -xzf "$tmp/source.tar.gz" -C "$tmp/project" --strip-components=1 --no-same-owner
    for f in install.sh awsbot bot.py setup.py compose.yaml; do
        [[ -s "$tmp/project/$f" ]] || { echo "Missing $f" >&2; exit 1; }
    done
    mv -Tn "$tmp/project" "$dest"
    [[ ! -e "$tmp/project" ]] || exit 1
    rm -rf -- "$tmp"
    trap - EXIT
    echo "Installing in $dest. To resume after interruption: sh \"$dest/install.sh\""
    sh "$dest/install.sh"
}
main
