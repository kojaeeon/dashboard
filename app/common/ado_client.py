from dataclasses import dataclass, field
import os
import asyncio
import ssl
import sys
from urllib.parse import quote, urlsplit
import httpx
import requests


@dataclass(frozen=True)
class AdoConfig:
    base_url: str
    project: str
    pat: str = field(repr=False)
    api_version: str = '7.1'

    @classmethod
    def from_env(cls):
        values = [os.getenv(name, '').strip() for name in ('ADO_BASE_URL', 'ADO_PROJECT', 'ADO_PAT')]
        if not all(values):
            raise ValueError('ADO_BASE_URL, ADO_PROJECT, ADO_PAT 환경변수가 필요합니다.')
        parsed = urlsplit(values[0])
        if parsed.scheme not in {'http', 'https'} or not parsed.netloc or parsed.username or parsed.query or parsed.fragment:
            raise ValueError('ADO_BASE_URL must be an HTTP(S) organization/collection URL')
        return cls(*values, api_version=os.getenv('ADO_API_VERSION', '7.1'))


class AdoClient:
    """Shared async REST client. Supports Azure DevOps and Server collection URLs."""
    def __init__(self, config=None, *, transport=None, verify_tls=True):
        self.config = config or AdoConfig.from_env()
        verify = verify_tls
        if verify_tls and sys.platform == 'win32' and not (os.getenv('SSL_CERT_FILE') or os.getenv('SSL_CERT_DIR')):
            # The Windows trust store can include the organization's internal CA.
            verify = ssl.create_default_context()
        self._client = httpx.AsyncClient(
            base_url=f'{self.config.base_url.rstrip("/")}/{quote(self.config.project, safe="")}/_apis/',
            auth=httpx.BasicAuth('', self.config.pat), timeout=30,
            transport=transport, follow_redirects=False, verify=verify,
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        await self._client.aclose()

    async def request(self, method, path, **kwargs):
        response = await self._response(method, path, **kwargs)
        return self._json(response)

    async def _response(self, method, path, **kwargs):
        if path.startswith('/') or '..' in path or '://' in path:
            raise ValueError('Use a relative API path')
        params = dict(kwargs.pop('params', {}) or {})
        params.setdefault('api-version', self.config.api_version)
        try:
            response = await self._client.request(method, path, params=params, **kwargs)
            response.raise_for_status()
            return response
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            message = f'ADO 요청 실패 (HTTP {status})'
            if path.startswith('build/') and status in (401, 403):
                message += '. PAT의 Build (Read) 범위와 프로젝트의 빌드 조회 권한을 확인하세요.'
            elif path.startswith('build/') and status == 404:
                message += '. ADO_BASE_URL(조직/컬렉션), ADO_PROJECT 및 빌드 경로를 확인하세요.'
            raise RuntimeError(message) from None
        except httpx.TimeoutException:
            raise RuntimeError('ADO 요청 시간이 초과되었습니다.') from None
        except httpx.RequestError as exc:
            cause = exc
            while cause is not None:
                if isinstance(cause, ssl.SSLCertVerificationError):
                    raise RuntimeError(
                        'ADO HTTPS 인증서를 검증할 수 없습니다. 사내 CA 신뢰 설정 또는 SSL_CERT_FILE을 확인하세요.'
                    ) from None
                cause = cause.__cause__ or cause.__context__
            raise RuntimeError(f'ADO API 연결 실패 ({type(exc).__name__}). 주소와 프록시 설정을 확인하세요.') from None

    @staticmethod
    def _json(response):
        try:
            return response.json()
        except ValueError:
            raise RuntimeError('ADO 서버가 올바른 JSON 응답을 반환하지 않았습니다.') from None

    async def list_pipeline_builds(self, definition_id, *, branch='', finished_since=None):
        params = {'definitions': definition_id, '$top': 30, 'queryOrder': 'queueTimeDescending'}
        if branch:
            params['branchName'] = branch
        if finished_since:
            params.update(statusFilter='completed', minTime=finished_since, queryOrder='finishTimeAscending')

        builds = []
        tokens = set()
        while True:
            response = await self._response('GET', 'build/builds', params=params)
            builds.extend(self._json(response).get('value', []))
            token = response.headers.get('x-ms-continuationtoken')
            if not finished_since or not token:
                return builds
            if token in tokens:
                raise RuntimeError('ADO 빌드 목록의 페이지 토큰이 반복되었습니다.')
            tokens.add(token)
            params['continuationToken'] = token

    async def build_timeline(self, build_id):
        result = await self.request('GET', f'build/builds/{int(build_id)}/timeline')
        return result.get('records', [])

    async def build_log(self, build_id, log_id):
        path = f'build/builds/{int(build_id)}/logs'
        logs = await self.request('GET', path)
        log = next((item for item in logs.get('value', []) if item.get('id') == log_id), {})
        start = max(0, (log.get('lineCount') or 0) - 120)
        response = await self._response('GET', f'{path}/{int(log_id)}',
                                        params={'startLine': start, 'endLine': start + 119},
                                        headers={'Accept': 'text/plain'})
        return response.text

    async def query_wiql(self, query):
        return await asyncio.to_thread(self.query_wiql2, query)

    def query_wiql2(self, wiql):
        return self._work_request('POST', 'wit/wiql', json={'query': wiql})

    def _work_request(self, method, path, **kwargs):
        params = dict(kwargs.pop('params', {}) or {})
        params.setdefault('api-version', self.config.api_version)
        url = f'{self.config.base_url.rstrip("/")}/_apis/{path}'
        try:
            response = getattr(requests, method.lower())(
                url, params=params, auth=('', self.config.pat),
                verify=False, timeout=30, **kwargs,
            )
            response.raise_for_status()
            return response.json()
        except requests.HTTPError as exc:
            raise RuntimeError(f'ADO 요청 실패 (HTTP {exc.response.status_code})') from None
        except requests.RequestException:
            raise RuntimeError('ADO 서버에 연결할 수 없습니다. URL과 네트워크를 확인하세요.') from None
        except ValueError:
            raise RuntimeError('ADO 서버가 올바른 JSON 응답을 반환하지 않았습니다.') from None

    def get_workitems(self, ids, *, fields=None, as_of=None):
        if not ids:
            return {'value': []}
        params = {'ids': ','.join(map(str, ids))}
        if fields is not None:
            params['fields'] = ','.join(fields)
        if as_of is not None:
            params['asOf'] = as_of
        return self._work_request('GET', 'wit/workitems', params=params)

    async def get_work_items(self, ids, *, fields=None, as_of=None):
        items = []
        for start in range(0, len(ids), 200):
            result = await asyncio.to_thread(
                self.get_workitems, ids[start:start + 200],
                fields=fields, as_of=as_of,
            )
            items.extend(result.get('value', []))
        return items

    async def list_repositories(self):
        return await self.request('GET', 'git/repositories')

    async def compare_commits(self, repository, base, target):
        return await self.request('GET', f'git/repositories/{quote(repository, safe="")}/diffs/commits', params={
            'baseVersion': base, 'baseVersionType': 'commit',
            'targetVersion': target, 'targetVersionType': 'commit',
        })

