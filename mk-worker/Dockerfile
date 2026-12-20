FROM mcr.microsoft.com/playwright/python:v1.55.0-noble
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends x11vnc novnc websockify xauth && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir playwright==1.55.0
WORKDIR /app
COPY mkeeper.crx worker.py ./
RUN echo '4c08b10e4dba5b103c6af795cd27d40086f4b4a5c2918cdc23c81faa7edc7d43  mkeeper.crx' | sha256sum -c - && python -m zipfile -e mkeeper.crx extension
CMD ["sh","-ec","mkdir -p /data/profile && chown -R pwuser:pwuser /data/profile && chmod 700 /data/profile && exec runuser -u pwuser -- xvfb-run -a -s '-screen 0 1360x820x24 -nolisten tcp' python -u worker.py"]
