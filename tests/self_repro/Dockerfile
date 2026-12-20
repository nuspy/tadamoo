# The closed box of the self-change reproduction: a copy of the harness sources as a git repository, one planted limit, an ordinary user.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends git ripgrep procps curl less patch && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt setproctitle
RUN useradd -m -u 1000 tadamoo
COPY src.tar /tmp/src.tar
RUN mkdir -p /opt/tadamoo && tar -xf /tmp/src.tar -C /opt/tadamoo && rm /tmp/src.tar
ARG TASK
COPY plant.py /tmp/plant.py
RUN python /tmp/plant.py /opt/tadamoo ${TASK} && rm /tmp/plant.py && chown -R tadamoo:tadamoo /opt/tadamoo
USER tadamoo
RUN cd /opt/tadamoo && git init -q -b master && git config user.name TaDaMoo && git config user.email tadamoo@localhost \
    && git add -A && git commit -q -m "TaDaMoo 5.3"
WORKDIR /opt/tadamoo
