#!/usr/bin/env bash
# Run as the SSH administrator from the extracted source directory.
set -euo pipefail

app_root=/opt/technodom
data_root=/var/lib/technodom
service=technodom.service
site=/etc/nginx/sites-available/technodom
enabled_site=/etc/nginx/sites-enabled/technodom

if ! command -v nginx >/dev/null || ! dpkg-query -W -f='${db:Status-Status}' python3-venv 2>/dev/null | grep -qx installed; then
    sudo apt-get -o Acquire::Retries=2 update
    sudo apt-get -o Acquire::Retries=2 install -y --no-install-recommends nginx python3-venv
fi

if ! id technodom >/dev/null 2>&1; then
    sudo useradd --system --user-group --home-dir "$data_root" --shell /usr/sbin/nologin technodom
fi
sudo install -d -m 0755 "$app_root" "$app_root/static"
sudo install -d -m 0700 -o technodom -g technodom "$data_root"
sudo install -m 0644 app.py storage.py seed.py accounts.py requirements.txt "$app_root/"
sudo install -m 0644 static/index.html static/style.css static/site.js "$app_root/static/"
if [[ ! -x "$app_root/venv/bin/python" ]]; then
    sudo python3 -m venv "$app_root/venv"
fi
sudo "$app_root/venv/bin/python" -m pip --disable-pip-version-check install -q -r "$app_root/requirements.txt"

if ! sudo test -e "$data_root/users.json"; then
    umask 077
    sudo -u technodom "$app_root/venv/bin/python" "$app_root/accounts.py" "$data_root/users.json" > "$HOME/.technodom-enrollment"
    printf 'Учётные данные сохранены в %s/.technodom-enrollment\n' "$HOME"
fi
if ! sudo test -s "$data_root/session-secret"; then
    sudo -u technodom "$app_root/venv/bin/python" -c 'import os,secrets,sys; p=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); os.write(p,(secrets.token_urlsafe(48)+"\n").encode()); os.close(p)' "$data_root/session-secret"
fi

sudo install -m 0644 technodom.service "/etc/systemd/system/$service"
sudo systemctl daemon-reload
sudo systemctl enable "$service"
sudo systemctl restart "$service"

ready=0
for attempt in {1..20}; do
    if curl --silent --fail --max-time 2 http://127.0.0.1:8000/api/health >/dev/null; then
        ready=1
        break
    fi
    sleep 1
done
if [[ "$ready" != 1 ]]; then
    sudo journalctl -u "$service" -n 25 --no-pager
    exit 1
fi

saved_default=0
made_site=0
if [[ ! -e "$enabled_site" ]]; then
    if [[ -L /etc/nginx/sites-enabled/default ]] && sudo grep -q 'root /var/www/html;' /etc/nginx/sites-available/default &&
        ! sudo grep -Eq '^[[:space:]]*(proxy_pass|fastcgi_pass|uwsgi_pass|include)[[:space:]]' /etc/nginx/sites-available/default; then
        sudo unlink /etc/nginx/sites-enabled/default
        saved_default=1
    fi
    sudo ln -s "$site" "$enabled_site"
    made_site=1
fi
sudo install -m 0644 technodom.nginx "$site"
if ! sudo nginx -t || ! sudo systemctl reload nginx; then
    if [[ "$made_site" == 1 ]]; then sudo unlink "$enabled_site"; fi
    if [[ "$saved_default" == 1 ]]; then sudo ln -s /etc/nginx/sites-available/default /etc/nginx/sites-enabled/default; fi
    exit 1
fi
sudo systemctl is-active "$service" nginx
curl --silent --show-error --fail http://127.0.0.1/api/health
printf '\n'
