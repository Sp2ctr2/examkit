"""Accounts test for `ek ui --users`:  python3 usertest.py   (prints USERTEST PASS / FAIL)

Two people sign up; A creates an exam and starts a job.  B must not see A's exam in the list, open it,
read its files/images, see or stop A's job; without signing in nothing but the login answers."""
import os, sys, json, time, socket, tempfile, subprocess, urllib.request, urllib.error, http.cookiejar
ENG = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, ENG)
from geom import ek_cmd

root = tempfile.mkdtemp(prefix='examkit_users_')
port = (lambda s_: (s_.bind(('127.0.0.1', 0)), s_.getsockname()[1], s_.close())[1])(socket.socket())
srv = subprocess.Popen(ek_cmd('ui', root, '--port', port, '--users'), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
B = f'http://127.0.0.1:{port}/api/'


def client():
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(op, path, body=None, method=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(B + path, data=data, method=method or ('POST' if data else 'GET'), headers={'Content-Type': 'application/json'})
    try:
        with op.open(req, timeout=60) as r: return r.status, json.loads(r.read() or b'{}')
    except urllib.error.HTTPError as e:
        try: return e.code, json.loads(e.read() or b'{}')
        except Exception: return e.code, {}


bad = []
def check(cond, msg):
    print(('  ok   ' if cond else '  FAIL ') + msg)
    if not cond: bad.append(msg)


try:
    for _ in range(120):
        try: urllib.request.urlopen(B + 'profiles', timeout=2); break
        except Exception: time.sleep(0.5)
    anon, a, b = client(), client(), client()
    check(call(anon, 'exams')[0] == 401, '로그인 없이 시험 목록 → 401')
    check(call(anon, 'me')[1].get('users') is True, '계정 모드 표시')
    check(call(a, 'signup', dict(user='kim', password='secret-1'))[0] == 200, 'A 계정 만들기')
    check(call(b, 'signup', dict(user='lee', password='secret-2'))[0] == 200, 'B 계정 만들기')
    check(call(anon, 'login', dict(user='kim', password='wrong-pw'))[0] == 401, '틀린 비밀번호 거부')
    check(call(a, 'signup', dict(user='kim', password='other-pw'))[0] != 200, '같은 이름 중복 거부')
    st, ex = call(a, 'exams', dict(name='kim-수학', title='김 선생님 수학', profile='a4-2col'))
    check(st == 200, 'A 시험 만들기')
    names_a = [e['name'] for e in call(a, 'exams')[1].get('exams', [])]
    names_b = [e['name'] for e in call(b, 'exams')[1].get('exams', [])]
    check('kim-수학' in names_a, 'A 목록에 A 시험')
    check('kim-수학' not in names_b, 'B 목록에 A 시험 없음')
    import urllib.parse as up
    q = up.quote('kim-수학')
    check(call(b, f'exams/{q}')[0] == 404, 'B가 A 시험 열기 → 404')
    check(call(b, f'exams/{q}/config')[0] == 404, 'B가 A 설정 읽기 → 404')
    check(call(b, f'exams/{q}/file?path=config.json')[0] == 404, 'B가 A 파일 받기 → 404')
    check(call(b, f'exams/{q}/text/1', dict(text='x'), 'PUT')[0] == 404, 'B가 A 본문 고치기 → 404')
    check(call(b, f'exams/{q}', method='DELETE')[0] == 404, 'B가 A 시험 삭제 → 404')
    st, job = call(a, f'exams/{q}/run', dict(step='tidy'))
    check(st == 200 and job.get('id'), 'A 작업 실행')
    jid = job.get('id', 'x')
    check(call(b, f'jobs/{jid}')[0] == 404, 'B가 A 작업 기록 보기 → 404')
    check(call(b, f'jobs/{jid}/stop', {}, 'POST')[0] == 404, 'B가 A 작업 중지 → 404')
    check(all(j['exam'] != 'kim-수학' for j in call(b, 'jobs')[1]), 'B 작업 목록에 A 작업 없음')
    check(call(b, 'exams', dict(name='kim-수학', title='같은 이름', profile='a4-2col'))[0] == 200, 'B도 같은 이름의 자기 시험을 만들 수 있음')
    check(os.path.isdir(os.path.join(root, 'users', 'kim', 'kim-수학')) and os.path.isdir(os.path.join(root, 'users', 'lee', 'kim-수학')), '사람마다 따로 저장')
    call(a, 'logout', {}, 'POST')
    check(call(a, 'exams')[0] == 401, '로그아웃 후 401')
    check(call(a, 'login', dict(user='kim', password='secret-1'))[0] == 200 and call(a, 'exams')[0] == 200, '다시 로그인')
finally:
    srv.terminate()
print('USERTEST ' + ('PASS' if not bad else f'FAIL ({len(bad)})'))
sys.exit(1 if bad else 0)
