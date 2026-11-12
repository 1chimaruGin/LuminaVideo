#!/bin/sh
# Nightly backups, on the server, into /root/lumina-backups (issue #28). Run by the `backup`
# service in compose.prod.yml; it starts with one backup, then one a day.
#
#   db-YYYY-MM-DD.dump        the whole database (pg_dump custom format), the last 14 kept
#   voices-YYYY-MM-DD.tar     friends' recordings and agreements (the `voicerec` volume), the last 3
#
# Restore the database:  pg_restore -h postgres -U lumina -d lumina --clean --if-exists db-….dump
# Copy them to the PC:   scp 'root@api.lumina-video.app:/root/lumina-backups/*' <folder>
# Media (uploads, exports) is not here: it is large, and exports can be made again.
set -eu
while :; do
  day=$(date -u +%F)
  pg_dump -h postgres -U lumina -Fc lumina > "/backups/db-$day.dump.part"
  mv "/backups/db-$day.dump.part" "/backups/db-$day.dump"
  tar -cf "/backups/voices-$day.tar.part" -C /voicerec .
  mv "/backups/voices-$day.tar.part" "/backups/voices-$day.tar"
  ls -1t /backups/db-*.dump | tail -n +15 | xargs -r rm -f
  ls -1t /backups/voices-*.tar | tail -n +4 | xargs -r rm -f
  echo "backup: $day done ($(du -sh /backups | cut -f1) in all)"
  sleep 86400
done
