FROM mcr.microsoft.com/playwright:v1.55.1-noble@sha256:2f29369043d81d6d69a815ceb80760f55e85f5020371ad06a4d996f18503ad1c
WORKDIR /app
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund && install -d -m 0755 -o 999 -g 999 /proof
COPY tests/*.ts ./
ENV HOME=/tmp
USER 999:999
CMD ["npx", "playwright", "test"]
