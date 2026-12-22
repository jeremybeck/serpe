#!/usr/bin/env python3
"""Prepare only the named P4b 25,000,000,000-byte local disk image.

Privileged helper is used solely for loop attachment in Docker's Linux VM.
Never formats an existing image, deletes a volume or changes Docker's global disk.
After a Docker VM restart re-run to reattach before starting the capped database.
"""
import json
import subprocess

IMAGE='postgis/postgis:17-3.5'
BACKING='serpe-p4b-cap-int83_image'
VOLUME='serpe-p4b-cap-int83_data'

def run(command):
    return subprocess.check_output(command,text=True).strip()

def main():
    run(['docker','volume','create',BACKING])
    script="""set -eu
image=/p4b-disk/serpe-p4b-cap-int83.ext4
if [ ! -e "$image" ]; then
  truncate -s 25000000000 "$image"
  mkfs.ext4 -q -F -m 0 "$image"
fi
test "$(stat -c %s "$image")" = 25000000000
device=$(losetup -j "$image" | cut -d: -f1)
if [ -z "$device" ]; then device=$(losetup --find --show "$image"); fi
test "$(printf '%s\\n' "$device" | wc -l)" = 1
printf '%s\\n' "$device"
"""
    device=run(['docker','run','--rm','--privileged','-v',BACKING+':/p4b-disk',IMAGE,'sh','-c',script])
    if not device.startswith('/dev/loop') or not device[len('/dev/loop'):].isdigit():
        raise ValueError('Unexpected loop attachment: '+device)
    exists=subprocess.run(['docker','volume','inspect',VOLUME],capture_output=True,text=True)
    if exists.returncode==0:
        options=json.loads(exists.stdout)[0]['Options']
        if options!={'type':'ext4','device':device,'o':'rw'}:
            raise ValueError('Existing capped volume points at a different device; do not modify it while mounted')
    else:
        run(['docker','volume','create','--driver','local','--opt','type=ext4','--opt','device='+device,'--opt','o=rw',VOLUME])
    print(json.dumps({'backing_volume':BACKING,'data_volume':VOLUME,'device':device,'disk_image_bytes':25000000000}))
if __name__=='__main__':main()
