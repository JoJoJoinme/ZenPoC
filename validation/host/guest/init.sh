#!/bin/busybox sh
# Used ONLY as PID 1 in the isolated, disk-image-backed lab.
[ "$$" = 1 ] || exit 10
/bin/busybox --install -s /bin
export PATH=/bin
mount -t proc proc /proc
grep -q zen_poc_lab=1 /proc/cmdline || exit 11
mount -t sysfs sys /sys
mount -t devtmpfs dev /dev
mount -t tmpfs tmp /tmp
exec </dev/ttyS0 >/dev/ttyS0 2>&1
stty -echo
insmod /virtio_blk.ko || exit 12
for i in $(seq 1 100);do [ -b /dev/vda ] && break; sleep 0.1;done
mount -t ext4 /dev/vda /state || exit 13
cd /test
export HOME=/tmp TZ=UTC LC_ALL=C LD_LIBRARY_PATH=/lib
export ZEN_REVIEW_STRICT=1 ZEN_REVIEW_AUTH=approved
mkfifo /tmp/hold
exec 3<> /tmp/hold
stamp() {
 echo "STAMP $(cat /proc/sys/kernel/random/boot_id) $(cut -d' ' -f1 /proc/uptime) $(date +%s) $(ls /sys/class/net | xargs)"
}
echo "KERNEL $(uname -r)"
stamp
echo 'LAB_READY'
while read -r verb slot seconds;do
 case "$slot" in a|b|c|d|e|f|g|h) ;; *) echo BAD_REQUEST; continue;; esac
 export ZEN_REVIEW_SANDBOX=/state/$slot
 mkdir -p "$ZEN_REVIEW_SANDBOX"
 code=0
 stamp
 case "$verb" in
  arm)
   case "$seconds" in 300|960|1800|3600|5400|7200) ;; *) echo BAD_TIME; continue;; esac
   ./host arm-hold "$seconds" Maps Messages <&3 >/tmp/latest 2>/tmp/err &
   p=$!
   for i in $(seq 1 240);do
    [ -s /tmp/latest ] && break
    if ! kill -0 "$p" 2>/dev/null;then break;fi
    sleep 0.1
   done
   cat /tmp/latest
   cat /tmp/err
   kill -9 "$p" 2>/dev/null || code=1
   wait "$p" 2>/dev/null
   echo "STOP_CODE $?"
   ;;
  inspect) ./host inspect || code=$?;;
  callback) ./extension primary-start || code=$?;;
  deadline) ./extension primary-end || code=$?;;
  warning) ./extension backup-will-start || code=$?;;
  backup) ./extension backup-start || code=$?;;
  manual) ./extension shield-button || code=$?;;
  drop) rm -f "$ZEN_REVIEW_SANDBOX"/shield.json "$ZEN_REVIEW_SANDBOX"/remove.json "$ZEN_REVIEW_SANDBOX"/automatic.json ;;
  plus|minus)
   grep -q zen_poc_clock=1 /proc/cmdline || exit 21
   [ "$$" = 1 ] && [ -b /dev/vda ] || exit 22
   case "$seconds" in 0|3600) shift_by=3600;; 90) shift_by=90;; *) exit 23;; esac
   now=$(date +%s)
   if [ "$verb" = plus ]; then goal=$((now+shift_by));else goal=$((now-shift_by));fi
   date -u -s "@$goal" || code=1
   ;;
  sync) sync;;
  witness) sha256sum "$ZEN_REVIEW_SANDBOX"/sessions-v1.json;;
  halt) sync; cd /; umount /state && echo "UNMOUNTED";;
  *) code=99;;
 esac
 stamp
 echo "FINISHED $verb $slot $code"
done
