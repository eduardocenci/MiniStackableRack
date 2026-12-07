#!/bin/sh
# Start the USB HID driver, then upsd in the foreground. If the driver dies (station
# unplugged, USB reset) the loop restarts it; if upsd dies the container exits and
# Docker restarts it.
set -u
mkdir -p /run/nut && chown nut:nut /run/nut && chmod 770 /run/nut

# upsd.users = the read-only monuser from git + the rackpower account when its password
# is set (nut-upsd.env, chmod 600, not in git). rackpower may send shutdown.return and
# shutdown.stop and nothing else — used by rack-power at the end of an outage.
cp /etc/nut/upsd.users.base /etc/nut/upsd.users
if [ -n "${RACKPOWER_PASSWORD:-}" ]; then
  printf '\n[rackpower]\n  password = %s\n  instcmds = shutdown.return\n  instcmds = shutdown.stop\n' \
    "$RACKPOWER_PASSWORD" >> /etc/nut/upsd.users
  echo "nut-upsd: rackpower account enabled (shutdown.return, shutdown.stop)"
fi
chown root:nut /etc/nut/upsd.users && chmod 640 /etc/nut/upsd.users

start_driver() {
  upsdrvctl -u root start >/dev/null 2>&1
}

(
  while true; do
    # no pgrep in the slim image: the driver's own pid file says whether it is alive
    if ! kill -0 "$(cat /run/nut/usbhid-ups-ups.pid 2>/dev/null)" 2>/dev/null; then
      echo "nut-upsd: starting usbhid-ups"
      start_driver || echo "nut-upsd: driver did not start (UPS unplugged?) - retry in 10 s"
    fi
    sleep 10
  done
) &

exec upsd -F -u nut
