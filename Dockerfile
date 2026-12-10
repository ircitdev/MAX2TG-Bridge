FROM python:3.12-alpine AS builder

ENV MALLOC_ARENA_MAX=2

WORKDIR /app

RUN apk add --no-cache gcc musl-dev

COPY requirements.txt .
RUN pip install --no-cache-dir --progress-bar off -r requirements.txt

FROM python:3.12-alpine

WORKDIR /app

COPY --from=builder /usr/local/lib/python3.12/site-packages/ /usr/local/lib/python3.12/site-packages/

COPY . .

CMD ["python", "-m", "app.main"]
