# Table Box image: plain Python plus an unprivileged "guest" user.
# No extra packages, so the image build needs no internet access.
FROM python:3.12-slim

RUN useradd --create-home --shell /usr/sbin/nologin guest

WORKDIR /app
COPY app.py .

# 8080 = app (default inbound port), 9000 = lifecycle hooks
EXPOSE 8080 9000

# Runs as root so it can start the AI's code as "guest" and clean up after it.
CMD ["python3", "app.py"]
