const { execFileSync } = require('node:child_process');
const crypto = require('node:crypto');
const fs = require('node:fs/promises');
const http = require('node:http');
const path = require('node:path');

function zip(file, members) {
  execFileSync('python3', ['-c',
    "import json,sys,zipfile; z=zipfile.ZipFile(sys.argv[1],'w'); [z.writestr(n,d) for n,d in json.loads(sys.argv[2])]; z.close()",
    file, JSON.stringify(members)]);
}

async function fixture(base) {
  const site = path.join(base, 'site');
  await fs.mkdir(site);
  const files = {
    11: { members: [['Alpha/romfs/a.bin', 'a'], ['Beta/romfs/b.bin', 'b'], ['Gamma/exefs/p.ips', 'IPS32'], ['Gamma/romfs/c.bin', 'c'],
      ['Setup.exe', 'MZ']] },
    12: { members: [['Solo/romfs/s.bin', 's']], check: ['warn', 'clean'] },
    21: { members: [['Slow/romfs/z.bin', 'z']], delay: 4000 },
    31: { members: [['readme.txt', 'nothing the game reads']] },
    41: { members: [['Plain/romfs/p.bin', 'new']] },
  };
  for (const [id, entry] of Object.entries(files)) {
    entry.file = path.join(site, `f${id}.zip`);
    zip(entry.file, entry.members);
    entry.data = await fs.readFile(entry.file);
  }
  const entryFor = id => {
    const { data, check = ['ok', 'clean'] } = files[id];
    return { _idRow: Number(id), _sFile: `f${id}.zip`, _nFilesize: data.length, _sMd5Checksum: crypto.createHash('md5').update(data).digest('hex'),
      _tsDateAdded: 1790000000, _sVersion: '1.0', _sDescription: `option ${id}`, _sAnalysisResult: check[0], _sAvResult: check[1],
      _sDownloadUrl: `https://gamebanana.com/dl/${id}` };
  };
  const pages = {
    1001: { name: 'Blue Tunic Pack', files: [11, 12] },
    1002: { name: 'Slow Download', files: [21] },
    1003: { name: 'Only Documents', files: [31] },
    1004: { name: 'Plain Update', files: [41] },
    1005: { name: 'Withdrawn', files: [], gone: true },
  };
  const requests = [];
  const server = http.createServer((request, response) => {
    requests.push(request.url);
    const page = request.url.match(/^\/apiv11\/Mod\/(\d+)\/ProfilePage$/);
    const list = request.url.match(/^\/apiv11\/File\/(\d+)\/RawFileList$/);
    const download = request.url.match(/^\/dl\/(\d+)$/);
    const archive = request.url.match(/^\/files\/f(\d+)\.zip$/);
    if (page && pages[page[1]]) {
      const entry = pages[page[1]];
      response.setHeader('Content-Type', 'application/json');
      response.end(JSON.stringify({ _idRow: Number(page[1]), _sName: entry.name, _aGame: { _idRow: 26242, _sName: 'Other Game' },
        _aSubmitter: { _sName: 'Someone' }, _sVersion: '2.1', _tsDateUpdated: 1790000000,
        _sProfileUrl: `https://gamebanana.com/mods/${page[1]}`, _aFiles: entry.files.map(entryFor),
        _bIsTrashed: Boolean(entry.gone) }));
    } else if (list && files[list[1]]) {
      response.end(files[list[1]].members.map(([name]) => name).join('\n'));
    } else if (download && files[download[1]]) {
      response.writeHead(302, { Location: `/files/f${download[1]}.zip` });
      response.end();
    } else if (archive && files[archive[1]]) {
      const entry = files[archive[1]];
      const send = () => { response.setHeader('Content-Length', entry.data.length); response.end(entry.data); };
      if (entry.delay) setTimeout(send, entry.delay); else send();
    } else {
      response.writeHead(404);
      response.end();
    }
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  return { server, requests, url: `http://127.0.0.1:${server.address().port}/apiv11/` };
}

module.exports = { gamebananaFixture: fixture };
