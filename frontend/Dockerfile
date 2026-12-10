FROM node:20-alpine AS build
WORKDIR /app
COPY package*.json ./
RUN npm ci
COPY . .
# Empty string so API calls use relative paths (e.g. /api/...) and nginx routes them
ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL
RUN npm run build
# Commit this build came from, served at /version.txt (set by deploy.sh)
ARG GIT_SHA=unknown
RUN echo "$GIT_SHA" > dist/version.txt

FROM nginx:1.31-alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80