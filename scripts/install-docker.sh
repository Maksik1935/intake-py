#!/bin/sh
# Запуск от root, если для Docker или curl нужны системные пакеты.
set -eu
umask 022
. /etc/os-release
die() { echo "$*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "Для установки пакетов нужен root."
if command -v docker >/dev/null; then
    existing=yes
else
    existing=no
fi

case "$ID" in
    debian|ubuntu)
        export DEBIAN_FRONTEND=noninteractive
        apt-get update
        apt-get install -y --no-remove ca-certificates curl
        if [ "$existing" = no ]; then
            base="https://download.docker.com/linux/$ID"
            suite=${UBUNTU_CODENAME:-${VERSION_CODENAME:?Не определена версия ОС}}
            install -d -m 0755 /etc/apt/keyrings
            key=/etc/apt/keyrings/docker.asc
            if ! grep -qs "download.docker.com/linux/$ID" /etc/apt/sources.list /etc/apt/sources.list.d/*.list /etc/apt/sources.list.d/*.sources; then
                curl -fsSL --retry 3 "$base/gpg" -o "$key"
                chmod 0644 "$key"
                cat > /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: $base
Suites: $suite
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: $key
EOF
            fi
            apt-get update
            apt-get install -y --no-remove docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
        elif ! docker compose version >/dev/null 2>&1 || ! docker buildx version >/dev/null 2>&1; then
            if dpkg-query -W docker.io >/dev/null 2>&1; then
                if [ "$ID" = ubuntu ]; then compose=docker-compose-v2; else compose=docker-compose; fi
                apt-get install -y --no-remove docker-buildx "$compose"
            else
                apt-get install -y --no-remove docker-buildx-plugin docker-compose-plugin
            fi
        fi
        ;;
    fedora|rhel|centos|rocky|almalinux)
        if ! command -v curl >/dev/null; then dnf -y install ca-certificates curl; fi
        if [ "$existing" = no ]; then
            case "$ID" in rocky|almalinux) repo=centos ;; *) repo=$ID ;; esac
            curl -fsSL --retry 3 "https://download.docker.com/linux/$repo/docker-ce.repo" \
                -o /etc/yum.repos.d/docker-ce.repo
            dnf -y install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
        elif ! docker compose version >/dev/null 2>&1 || ! docker buildx version >/dev/null 2>&1; then
            dnf -y install docker-buildx-plugin docker-compose-plugin
        fi
        ;;
    *)
        die "Для $ID установите Docker Engine, Compose v2+, Buildx и curl, затем повторите запуск."
        ;;
esac
if [ "$existing" = no ]; then systemctl enable --now docker; fi
