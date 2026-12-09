# Production image of the staff SPA: built as the unprivileged `node` user, served by unprivileged nginx on port 8080.
# Base images are pinned by digest (the tag in each reference is for people; docs/DEVELOPMENT.md, "Image digests").

# node:24-alpine
FROM node:24-alpine@sha256:c20202e30389495313c0525dea9595a486ff2b09dda6bdf40bf95706e2498a54 AS build
USER node
WORKDIR /home/node/app
COPY --chown=node:node package.json package-lock.json .npmrc ./
# Exactly the lockfile; no install scripts run.
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY --chown=node:node . .
RUN npm run build

# nginxinc/nginx-unprivileged:1.30-alpine (stable line; runs as uid 101, never as root)
FROM nginxinc/nginx-unprivileged:1.30-alpine@sha256:f5116ed4606f3eb015dd4a8e28cb9b351476dc0ad4bc6e9f93b19cec130cdf03
COPY nginx/spa.conf /etc/nginx/conf.d/default.conf
COPY nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /home/node/app/dist /usr/share/nginx/html
USER 101
EXPOSE 8080
