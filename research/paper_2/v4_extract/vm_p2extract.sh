#!/bin/bash
# Paper 2 v4, step 2 on ONE Spot machine: extract_v4.py on paper 1's 629 saved mask archives (FLAMeS components + the
# application's DIS verdict). Read-only on the masks; no segmentation. Results to gs://mstool-research-data/paper2/v4/<run>/out.
# Project mstool-research only; resumable (finished scans are skipped); the machine deletes itself at the end.
exec > /var/log/job.log 2>&1
set -x
MD="http://metadata/computeMetadata/v1/instance"
meta(){ curl -sf -H "Metadata-Flavor: Google" "$MD/$1" 2>/dev/null || true; }
NAME=$(meta name); ZONE=$(meta zone | awk -F/ '{print $NF}'); RUN=$(meta attributes/run); SHA=$(meta attributes/sha)
BK="gs://mstool-research-data"; OUT="$BK/paper2/v4/$RUN"
sync_out(){ gcloud storage rsync -r /w/out "$OUT/out" --quiet 2>/dev/null || true; gcloud storage cp /var/log/job.log "$OUT/logs/$NAME.log" --quiet 2>/dev/null || true; }
finish(){ sync_out; gcloud compute instances delete "$NAME" --zone "$ZONE" --quiet; }
trap finish EXIT
[ -n "$RUN" ] && [ -n "$SHA" ] || exit 1
mkdir -p /w/out /w/m/main-1/masks /w/m/pan-1/masks /w/repo && cd /w
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq && apt-get install -y -qq python3-venv 2>&1 | tail -1
gcloud storage rsync -r "$OUT/out" /w/out --quiet 2>/dev/null || true
gcloud storage cp "$OUT/code/bundle.tgz" /w/bundle.tgz --quiet && tar -xzf /w/bundle.tgz -C /w/repo || exit 1
# The application's pinned versions (backend/requirements.txt) of only the packages its two rule modules import (checked 2026-12-05).
python3 -m venv /opt/app && /opt/app/bin/pip install -q numpy==1.26.4 scipy==1.13.1 nibabel==5.3.0 pydicom==2.4.4 Pillow==10.4.0 \
  python-json-logger==2.0.7 pydantic==2.11.7 pydantic-settings==2.5.2 fastapi==0.115.0 || exit 1
gcloud storage cp "$BK/p1run/main-1/masks/*" /w/m/main-1/masks/ --quiet && gcloud storage cp "$BK/p1run/pan-1/masks/*" /w/m/pan-1/masks/ --quiet || exit 1
ls /w/m/main-1/masks | wc -l; ls /w/m/pan-1/masks | wc -l; df -h /
(while sleep 300; do sync_out; done) &
N=$(nproc); PIDS=""
for i in $(seq 0 $((N-1))); do
  (cd /w/repo && NO_GCE_CHECK=True GCE_METADATA_HOST=127.0.0.1:9 GOOGLE_APPLICATION_CREDENTIALS=/nonexistent/none.json \
     GOOGLE_CLOUD_PROJECT=mstool-offline-tests BACKEND_SHA=$SHA OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 \
     /opt/app/bin/python papers/P2_faithful_but_false/v4/code/extract_v4.py /w/out/shard_$i.jsonl --local /w/m --shard $i/$N \
     > /w/shard_$i.log 2>&1) &
  PIDS="$PIDS $!"
done
wait $PIDS
tail -n 3 /w/shard_*.log
cat /w/out/shard_*.jsonl | wc -l
echo "ALL FINISHED"
