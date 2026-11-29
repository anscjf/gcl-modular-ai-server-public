FROM python:3.12-slim-bookworm
# Fixed official runtime, downloaded at build time; no request selects executable.
ARG BLENDER_VERSION=5.1.1
ARG BLENDER_SHA256=6f9fff89fef154ef7974d1a1c4b916ab4bc1f5618bcb48d5befee1bd0a7c7f2a
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl xz-utils libx11-6 libxi6 libxrender1 libxfixes3 libxxf86vm1 libxkbcommon0 libsm6 libice6 libegl1 libgl1 libglib2.0-0 libgomp1 \
 && rm -rf /var/lib/apt/lists/*
RUN curl --fail --location --retry 3 "https://download.blender.org/release/Blender5.1/blender-${BLENDER_VERSION}-linux-x64.tar.xz" -o /tmp/blender.tar.xz \
 && echo "${BLENDER_SHA256}  /tmp/blender.tar.xz" | sha256sum --check \
 && mkdir -p /opt/blender && tar -xJf /tmp/blender.tar.xz -C /opt/blender --strip-components=1 \
 && rm /tmp/blender.tar.xz && /opt/blender/blender --background --version
WORKDIR /srv/campus
COPY requirements.lock.txt ./requirements.lock.txt
RUN pip install --no-cache-dir -r requirements.lock.txt
COPY app ./app
COPY web ./web
COPY resources ./resources
COPY blender ./blender
COPY render_start.py ./render_start.py
COPY assemble_payload.py ./assemble_payload.py
COPY payload_parts ./payload_parts
RUN python assemble_payload.py && rm -rf /srv/campus/payload_parts /srv/campus/assemble_payload.py
RUN useradd --uid 10001 --create-home campus \
 && mkdir -p data logs && chown -R campus:campus /srv/campus
ENV BLENDER_EXECUTABLE=/opt/blender/blender PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER campus
EXPOSE 10000
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s CMD python render_start.py --healthcheck
CMD ["python", "render_start.py"]
