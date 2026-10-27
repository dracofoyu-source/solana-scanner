#!/usr/bin/env bash
# Installs candle-collect (the log-only coin collector, collector/collect.py) as a systemd unit, the same way
# candle-server/install_services.sh sets up candle-discord. Run on the server as ubuntu, from ~/candle/solana-scanner:
#   bash collector/install_unit.sh          writes /etc/systemd/system/candle-collect.service, enables and starts it
# Undo: sudo systemctl disable --now candle-collect  (data/collect/ stays; the unit file can stay, disabled)
# Pause without stopping: touch data/collect/OFF (or OFF_<source>).
set -euo pipefail
H=/home/ubuntu
SCAN=$H/candle/solana-scanner
LOGDIR=$SCAN/data/collect
BIN=$H/candle/bin
PY=$H/venv/bin/python
mkdir -p "$LOGDIR"
sudo tee /etc/systemd/system/candle-collect.service >/dev/null <<EOF
[Unit]
Description=Candle: free coin collector (log only, never posts or trades)
After=network-online.target
Wants=network-online.target
StartLimitIntervalSec=3600
StartLimitBurst=5

[Service]
User=ubuntu
WorkingDirectory=$SCAN
Environment=PYTHONUNBUFFERED=1
Environment=TMPDIR=$H/tmp
ExecStartPre=$BIN/rotate_out.sh $LOGDIR collect
ExecStartPre=+/bin/sh -c 'touch $LOGDIR/collect.out $LOGDIR/collect.err; chown ubuntu:ubuntu $LOGDIR/collect.out $LOGDIR/collect.err'
ExecStart=$PY -u -m collector
ExecStartPost=/bin/sh -c 'echo \$MAINPID > $LOGDIR/collect.pid'
StandardOutput=append:$LOGDIR/collect.out
StandardError=append:$LOGDIR/collect.err
Restart=on-failure
RestartSec=120
# exit 2: another collector already holds data/collect/.lock -- don't keep retrying
RestartPreventExitStatus=2
TimeoutStopSec=30
Nice=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now candle-collect
systemctl is-active candle-collect
