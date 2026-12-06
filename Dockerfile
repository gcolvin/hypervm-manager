# The node manager as a container.
#
#   docker build -t hypervm-manager .
#   docker run --rm -p 8000:8000 -p 127.0.0.1:8005:8005 -v manager-state:/state hypervm-manager
#
# /state holds signing.pem, setup.json, manager.db and the logs: keep the
# volume, or the node's keys change (COMPAT.md 10.4).  docker-compose.yaml
# wires this to hypervm and the reference AIM.
FROM python:3.12-slim
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt
COPY manager /app/manager
WORKDIR /app
ENV PYTHONUNBUFFERED=1
EXPOSE 8000 8005
VOLUME ["/state"]
CMD ["python3", "-m", "manager", "--config", "/state/config.json"]
