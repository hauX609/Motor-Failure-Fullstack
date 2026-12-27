# Vite bakes VITE_* vars into the JS bundle at build time, so the API
# base URL has to be supplied as a build arg, not a runtime env var.
ARG VITE_API_BASE_URL=http://localhost:5001
ARG VITE_APP_ENV=production
ARG VITE_USE_MOCK_DATA=false

FROM node:20-slim AS build
WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

ARG VITE_API_BASE_URL
ARG VITE_APP_ENV
ARG VITE_USE_MOCK_DATA
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_APP_ENV=${VITE_APP_ENV} \
    VITE_USE_MOCK_DATA=${VITE_USE_MOCK_DATA}
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html

EXPOSE 80
