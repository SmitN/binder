/** @type {import('next').NextConfig} */
const backendUrl = process.env.BACKEND_URL || "http://backend:8000";

const nextConfig = {
  reactStrictMode: true,
  // One origin for the browser: /api/* is proxied to the FastAPI service, so there
  // is no CORS and the path-scoped refresh cookie (/api/auth/refresh) just works.
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/api/:path*` }];
  },
};

module.exports = nextConfig;
