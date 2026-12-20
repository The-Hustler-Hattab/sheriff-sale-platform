FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
ENV NUXT_TELEMETRY_DISABLED=1
RUN npm run build
FROM node:24-bookworm-slim
WORKDIR /app
COPY --from=build /app/.output ./.output
ENV NODE_ENV=production NITRO_HOST=0.0.0.0 NITRO_PORT=3000
USER node
EXPOSE 3000
CMD ["node",".output/server/index.mjs"]
