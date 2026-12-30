#!/bin/sh
set -eu
cd "$(dirname "$0")"
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
has() { command -v "$1" >/dev/null 2>&1; }
[ "$(stat -c %u .)" = "$(id -u)" ] || fail 'Run as the owner of this project directory.'
[ -f setup.py ] && [ -f awsbot ] || fail 'Incomplete package.'
. /etc/os-release
echo "Host: $PRETTY_NAME"
admin() {
    if [ "$(id -u)" = 0 ]; then "$@"
    elif has sudo; then sudo "$@"
    else fail 'Root or sudo required to install packages.'
    fi
}
updated=no
refresh() {
    case "$ID" in ubuntu|debian) ;; *) fail 'Automatic setup supports Ubuntu and Debian.';; esac
    if [ "$updated" = no ]; then
        admin apt-get update
        updated=yes
    fi
}
packages() {
    refresh
    admin env DEBIAN_FRONTEND=noninteractive apt-get install -y --no-remove "$@"
}
available() {
    apt-cache policy "$1" | grep -Eq 'Candidate: [0-9]'
}
export LC_ALL=C
umask 022
set --
has python3 || set -- "$@" python3
python3 -c "import cryptography" 2>/dev/null || set -- "$@" python3-cryptography
has unzip || set -- "$@" unzip
has curl || set -- "$@" curl
[ -s /etc/ssl/certs/ca-certificates.crt ] || set -- "$@" ca-certificates
if [ "$#" -gt 0 ]; then packages "$@"; fi

if ! has docker || ! docker compose version >/dev/null 2>&1 || ! docker buildx version >/dev/null 2>&1; then
    refresh
    if ! available docker-compose-plugin || ! available docker-buildx-plugin || { ! has docker && ! available docker-ce; }; then
        codename=${UBUNTU_CODENAME:-${VERSION_CODENAME:-}}
        case "$codename" in ''|*[!a-z0-9]*) fail 'Missing distribution codename.';; esac
        repo=/etc/apt/sources.list.d/awsbot-docker.sources
        if grep -qs "download.docker.com/linux/$ID" /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; then
            fail 'Docker repository already exists but required packages are missing. Check apt sources.'
        fi
        tmp=$(mktemp -d)
        trap 'rm -rf "$tmp"' EXIT
        curl -fsSL --retry 3 "https://download.docker.com/linux/$ID/gpg" -o "$tmp/key"
        admin install -d -m 0755 /etc/apt/keyrings
        admin install -m 0644 "$tmp/key" /etc/apt/keyrings/awsbot-docker.asc
        cat > "$tmp/repo" <<REPO
Types: deb
URIs: https://download.docker.com/linux/$ID
Suites: $codename
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/awsbot-docker.asc
REPO
        admin install -m 0644 "$tmp/repo" "$repo"
        updated=no
        refresh
    fi
    set --
    has docker || set -- "$@" docker-ce docker-ce-cli containerd.io
    docker compose version >/dev/null 2>&1 || set -- "$@" docker-compose-plugin
    docker buildx version >/dev/null 2>&1 || set -- "$@" docker-buildx-plugin
    if [ "$#" -gt 0 ]; then packages "$@"; fi
fi
if ! docker info >/dev/null 2>&1; then
    admin systemctl enable --now docker
elif has systemctl && systemctl is-active --quiet docker && ! systemctl is-enabled --quiet docker; then
    admin systemctl enable docker
fi
docker info >/dev/null 2>&1 || fail 'Cannot access Docker. Check daemon and login permissions.'
docker compose version
docker buildx version
umask 077
mkdir -p config data
docker compose build bot
if [ ! -f config/settings ]; then
    [ ! -e config/credentials ] || fail 'Partial existing configuration. Check config before continuing.'
    python3 setup.py --telegram-only
fi
[ -f config/credentials ] || fail 'Missing credentials.'
if [ ! -e .env ]; then
    printf 'BOT_UID=%s\nBOT_GID=%s\n' "$(id -u)" "$(id -g)" > .env
fi
chmod +x awsbot
python3 awsbot --link
docker compose up -d --no-build
docker compose ps
[ -n "$(docker compose ps --status running -q bot)" ] || fail 'Bot not running. Check docker compose logs --tail 80 bot.'
echo 'Bot container running. Open awsbot for management.'
if [ "${1:-}" != --from-menu ]; then
    exec python3 awsbot
fi
