# Zoiko Rooms web app (Next.js). Build context = repository root.
FROM node:22-alpine

WORKDIR /app
ENV NEXT_TELEMETRY_DISABLED=1

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# NEXT_PUBLIC_* values are baked into the browser bundle at build time: the API address the BROWSER calls.
ARG NEXT_PUBLIC_API_URL=http://localhost:8000
ENV NEXT_PUBLIC_API_URL=$NEXT_PUBLIC_API_URL
# Bound Node's memory for the build. Without a limit the compile can grow past what a small Docker VM has (about 4 GB on a laptop),
# which freezes Docker Desktop and kills the build half way. 1.5 GB is plenty for this app and leaves room for everything else.
RUN NODE_OPTIONS=--max-old-space-size=1536 npm run build

EXPOSE 3000
# The server-side address of the API (API_URL) is set at run time by docker compose.
CMD ["npm", "start", "--", "-H", "0.0.0.0", "-p", "3000"]
