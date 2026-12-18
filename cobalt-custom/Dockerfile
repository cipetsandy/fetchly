# Custom Cobalt API image with the upstream Instagram cover-image fix.
# Upstream base: imputnet/cobalt @ a636575b09de1fc55d9b8cd98cac88f5f2f16b42
# Instagram fix: d86e505f06fa964cfaa1aac203570a05ee7478a6
FROM node:24-alpine AS base
ENV PNPM_HOME="/pnpm"
ENV PATH="$PNPM_HOME:$PATH"

FROM base AS build
WORKDIR /app

RUN apk add --no-cache git python3 alpine-sdk

# Fetch the exact public upstream commit containing the Instagram extractor fix.
RUN git init /app \
    && git -C /app remote add origin https://github.com/imputnet/cobalt.git \
    && git -C /app fetch --depth=3 origin d86e505f06fa964cfaa1aac203570a05ee7478a6 \
    && git -C /app checkout --detach FETCH_HEAD

RUN corepack enable
RUN pnpm install --prod --frozen-lockfile
RUN pnpm deploy --filter=@imput/cobalt-api --prod /prod/api

FROM base AS api
WORKDIR /app

COPY --from=build --chown=node:node /prod/api /app
COPY --from=build --chown=node:node /app/.git /app/.git

USER node

EXPOSE 9000
CMD ["node", "src/cobalt"]
