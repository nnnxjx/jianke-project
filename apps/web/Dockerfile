FROM registry.jianke.com/library/bun:1.3.2 AS build

WORKDIR /app

COPY package.json bun.lock ./
ARG NPM_REGISTRY=http://registry.npm.jianke.com
RUN sed -i "s#http://registry.npm.jianke.com#${NPM_REGISTRY}#g" bun.lock && \
    bun install --frozen-lockfile

COPY . .
RUN bun run build

FROM registry.jianke.com/library/nginx:1.26.3

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.template /etc/nginx/conf.d/nginx.template

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD wget -qO- http://localhost:8080/ >/dev/null || exit 1

CMD envsubst '$RPA_PLATFORM_API' < /etc/nginx/conf.d/nginx.template > /etc/nginx/conf.d/default.conf && nginx -g 'daemon off;'
