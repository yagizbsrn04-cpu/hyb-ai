import type { NextConfig } from "next";

const dev = process.env.NODE_ENV === "development";
const backend = process.env.HYB_BACKEND ?? "http://127.0.0.1:8000";

// Production is a static export that the backend serves, so both share one origin and one cookie.
const config: NextConfig = dev
  ? { rewrites: async () => [{ source: "/api/:path*", destination: `${backend}/api/:path*` }] }
  : { output: "export", images: { unoptimized: true } };

export default config;
