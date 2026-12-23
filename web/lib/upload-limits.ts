const mib = 1024 * 1024;
export const multipartOverheadBytes = 64 * 1024;

export function cvUploadLimit() {
  const defaultVercelLimit = process.env.VERCEL === "1" &&
    process.env.VERCEL_SUPPORT_LARGE_REQUEST_BODY !== "1";
  return (defaultVercelLimit ? 4 : 10) * mib;
}
