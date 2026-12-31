# The cron service: backups only. It is separate so the app never holds backup keys.
FROM postgres:17-alpine@sha256:84962f84a57fd2e6333de040999ad81cb6497e10bbf428579955fec06c5db325
RUN apk add --no-cache age rclone curl bash coreutils tar
COPY backup.sh restore.sh prelude.sql checks.sql /ops/
USER postgres
ENTRYPOINT []
CMD ["bash", "/ops/backup.sh"]
