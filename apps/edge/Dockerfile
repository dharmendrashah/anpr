# The gate device image for a Jetson (arm64). Build from the repository root:
#   docker build -f apps/edge/Dockerfile -t anpr-edge .
# The base image must match the device's L4T release (see .docs/14-docker-and-deployment.md).
# The torch recipe is the one the production gate service already runs, kept in step with
# TORCH_WHEEL_URL in the old project's scripts/jetson_torch.py.
ARG L4T_BASE=nvcr.io/nvidia/l4t-jetpack:r36.4.0
FROM ${L4T_BASE}

ARG TORCH_WHEEL_URL=https://developer.download.nvidia.com/compute/redist/jp/v61/pytorch/torch-2.5.0a0+872d972e41.nv24.08.17622132-cp310-cp310-linux_aarch64.whl
ARG CUSPARSELT_URL=https://developer.download.nvidia.com/compute/cusparselt/redist/libcusparse_lt/linux-sbsa/libcusparse_lt-linux-sbsa-0.5.2.1-archive.tar.xz

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HOME=/tmp \
    PATH=/opt/venv/bin:$PATH

RUN rm -rf /var/lib/apt/lists/* \
 && apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends \
      python3 python3-venv python3-opencv libopenblas0 \
      gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-libav \
      ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*

ENV LD_LIBRARY_PATH=/usr/local/cuda/targets/aarch64-linux/lib
RUN mkdir -p /tmp/cusparselt "${LD_LIBRARY_PATH}" \
 && curl --retry 3 -fLs "${CUSPARSELT_URL}" | tar -xJ -C /tmp/cusparselt --strip-components=1 \
 && cp -a /tmp/cusparselt/lib/. "${LD_LIBRARY_PATH}/" \
 && test -e "${LD_LIBRARY_PATH}/libcusparseLt.so.0" \
 && rm -rf /tmp/cusparselt

# --system-site-packages keeps the apt OpenCV (with GStreamer) visible.
RUN python3 -m venv --system-site-packages /opt/venv \
 && pip install --no-cache-dir "numpy>=1.26.4,<2" "${TORCH_WHEEL_URL}"

# Copy the wheel from the old gate project's wheels/ folder into apps/edge/wheels/ first.
COPY apps/edge/wheels/torchvision-0.20.0a0+afc54f7-cp310-cp310-linux_aarch64.whl /tmp/
RUN pip install --no-cache-dir --no-deps /tmp/torchvision-*.whl && rm /tmp/torchvision-*.whl

WORKDIR /app
COPY apps/edge/requirements-edge.txt ./
RUN pip install --no-cache-dir -r requirements-edge.txt \
 && pip install --no-cache-dir --no-deps "ultralytics>=8.3"

# ffprobe tells the camera's codec so the hardware (NVDEC) decoder can be chosen, and
# gst-inspect lets a start-up check report a missing decoder. A separate layer, so the heavy layers
# above stay cached.
RUN apt-get -o Acquire::Retries=5 update \
 && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ffmpeg gstreamer1.0-tools \
 && rm -rf /var/lib/apt/lists/*

# The application is the last layer, so a code change never reruns an emulated step.
COPY packages/anpr-core /src/packages/anpr-core
COPY apps/ml /src/apps/ml
COPY apps/edge /src/apps/edge
RUN pip install --no-cache-dir --no-deps /src/packages/anpr-core /src/apps/ml /src/apps/edge \
 && rm -rf /src

ENV OPENCV_LOG_LEVEL=ERROR \
    YOLO_VERBOSE=False \
    OPENCV_FFMPEG_CAPTURE_OPTIONS="rtsp_transport;tcp|stimeout;5000000|max_delay;500000|fflags;+discardcorrupt+nobuffer|flags;+low_delay|reorder_queue_size;0"

ENTRYPOINT ["anpr-edge"]
CMD ["--config", "/etc/anpr-edge/config.json"]
