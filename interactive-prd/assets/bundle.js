// 离线 HTML 直接嵌入这个函数，所有依赖都要保留在函数内部。
window.createPrdBundle = function createPrdBundle({groups, format, project, version, scope}) {
  if (!Array.isArray(groups) || !['PRD', 'Spec'].includes(format) || !['all', 'diff'].includes(scope)) {
    throw new TypeError('请检查文档分组、类型和导出范围。');
  }
  // 标准 ZIP 的文件数包含索引，0xffff 和 0xffffffff 是 ZIP64 的保留值。
  if (groups.length + 1 >= 0xffff) throw new RangeError('文件太多，请缩小导出范围。');
  const encode = new TextEncoder();
  const table = new Uint32Array(256);
  for (let i = 0; i < table.length; i++) {
    let entry = i;
    for (let bit = 0; bit < 8; bit++) entry = (entry >>> 1) ^ (entry & 1 ? 0xedb88320 : 0);
    table[i] = entry;
  }
  function crc32(bytes) {
    let crc = 0xffffffff;
    for (const byte of bytes) crc = table[(crc ^ byte) & 255] ^ (crc >>> 8);
    return (crc ^ 0xffffffff) >>> 0;
  }

  // 文件名只看稳定编号。固定前缀避开 Windows 设备名，异常编号改用摘要。
  const used = new Set();
  const next = new Map();
  function filename(id) {
    const key = String(id ?? '').normalize('NFKC');
    const safe = /^[\p{L}\p{N}][\p{L}\p{N}_-]{0,79}$/u.test(key) && encode.encode(key).length <= 160;
    const stem = format + '-' + (safe ? key : 'id-' + crc32(encode.encode(key)).toString(16));
    const canonical = stem.toUpperCase();
    let serial = next.get(canonical) || 1;
    let name;
    do {
      name = stem + (serial === 1 ? '' : '-' + serial) + '.md';
      serial++;
    } while (used.has(name.toUpperCase()));
    next.set(canonical, serial);
    used.add(name.toUpperCase());
    return name;
  }
  function inline(text) {
    return String(text ?? '').replace(/[\s\p{Cc}\p{Cf}]+/gu, ' ').trim()
      .replace(/[\\\x60*_~\[\]<>!&|#$]/g, c => '&#' + c.charCodeAt(0) + ';');
  }
  const rows = [];
  let total = 0;
  const files = groups.map(({id, title, markdown, count}, index) => {
    if (typeof markdown !== 'string' || !Number.isSafeInteger(count) || count < 0) {
      throw new TypeError('第 ' + (index + 1) + ' 份文档的正文或数量无效。');
    }
    const name = filename(id);
    const link = '[' + (inline(title) || '未命名') + '](./' + encodeURIComponent(name) + ')';
    rows.push('| ' + (index + 1) + ' | ' + link + ' | ' + count + ' |');
    total += count;
    return {name:encode.encode(name), data:encode.encode(markdown)};
  });
  const readme = [
    '# ' + (inline(project) || '项目') + ' · ' + format + ' 目录', '',
    '版本 ' + (inline(version) || '未指定') + '　·　范围 ' + (scope === 'diff' ? '仅改动' : '完整版本'),
    '', '共 ' + files.length + ' 份文档，' + total + ' 项交互说明。', '',
    '| 编号 | 标题 | 说明数量 |', '| ---: | --- | ---: |', ...rows, ''
  ].join('\n');
  files.unshift({name:encode.encode('README.md'), data:encode.encode(readme)});

  // 每个文件有 30 字节本地头和 46 字节中央目录头，各带一份 UTF-8 文件名。
  const size = files.reduce((sum, f) => sum + 30 + 46 + 2 * f.name.length + f.data.length, 22);
  if (size >= 0xffffffff) throw new RangeError('压缩包太大，请缩小导出范围。');
  const zip = new Uint8Array(size);
  const view = new DataView(zip.buffer);
  let pos = 0;
  function u16(value) { view.setUint16(pos, value, true); pos += 2; }
  function u32(value) { view.setUint32(pos, value, true); pos += 4; }
  function append(bytes) { zip.set(bytes, pos); pos += bytes.length; }
  function header(file) {
    u16(20); u16(0x0800); u16(0); // 版本、UTF-8、原文存储
    u16(0); u16(0x21); // 固定 DOS 时间 1980-01-01，重复导出相同内容时字节一致
    u32(file.crc); u32(file.data.length); u32(file.data.length);
    u16(file.name.length); u16(0);
  }
  for (const file of files) {
    file.offset = pos;
    file.crc = crc32(file.data);
    u32(0x04034b50); header(file);
    append(file.name); append(file.data);
  }
  const directory = pos;
  for (const file of files) {
    u32(0x02014b50); u16(20); header(file);
    u16(0); u16(0); u16(0); u32(0); u32(file.offset);
    append(file.name);
  }
  const directorySize = pos - directory;
  u32(0x06054b50); u16(0); u16(0); u16(files.length); u16(files.length);
  u32(directorySize); u32(directory); u16(0);
  return zip;
};
