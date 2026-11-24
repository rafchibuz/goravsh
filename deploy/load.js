import http from 'k6/http';
import { check } from 'k6';
export const options = {
  scenarios: { burst: { executor: 'per-vu-iterations', vus: Number(__ENV.VUS || 1000), iterations: 1, maxDuration: '30s' } },
  thresholds: { http_req_failed: ['rate<0.01'], checks: ['rate>0.99'], http_req_duration: ['p(95)<500'] },
};
http.setResponseCallback(http.expectedStatuses(302));
export default function () {
  const res = http.get(__ENV.TEST_URL, { redirects: 0 });
  check(res, { '302 redirect': r => r.status === 302, 'location exists': r => !!r.headers.Location });
}
