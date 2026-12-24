FROM ghcr.io/home-assistant/base-python:3.14-alpine3.24

RUN pip install --no-cache-dir aiohttp==3.14.5

WORKDIR /app
COPY run.sh ./
COPY www www
COPY panel panel

# The base image's own start-up system isn't needed for a single program.
ENTRYPOINT []
CMD ["/app/run.sh"]
