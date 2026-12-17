FROM node:24-slim
RUN npm install -g pnpm@11.2.2
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/demo apps/demo
COPY apps/web/package.json apps/web/package.json
RUN pnpm install --frozen-lockfile
RUN pnpm --filter @bugpilot/demo build
USER node
CMD ["pnpm", "--filter", "@bugpilot/demo", "start"]
