#!/bin/zsh
set -e
cd "${0:A:h}"
print '局域网模式：请先关闭之前的应用启动窗口。'
print '本机管理员仍使用原账号登录；其他设备需要在同一可互通的网络中。'
for ember_interface in en0 en1 en2; do
  if ember_address=$(/usr/sbin/ipconfig getifaddr "$ember_interface" 2>/dev/null); then
    print "其他设备访问：http://${ember_address}:8765"
  fi
done
exec ./start.command --lan "$@"
