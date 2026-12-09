// Read only worksheet cells from the local E*TRADE expanded benefits export.
async function stockPlan(file, broker, currency) {
  if (broker !== 'E*TRADE') throw Error('Select E*TRADE for the stock-plan workbook.');
  const zip = await JSZip.loadAsync(await file.arrayBuffer());
  async function readXML(path) {
    const xml = new DOMParser().parseFromString(await zip.file(path).async('string'), 'application/xml');
    if (xml.getElementsByTagName('parsererror').length) throw Error('Invalid workbook XML.');
    return xml;
  }
  const strings = zip.file('xl/sharedStrings.xml')
    ? Array.from((await readXML('xl/sharedStrings.xml')).getElementsByTagName('si'), item => item.textContent) : [];
  const positions = [];
  for (const path of Object.keys(zip.files).filter(p => /^xl\/worksheets\/sheet\d+\.xml$/.test(p))) {
    const sheet = await readXML(path);
    const rows = Array.from(sheet.getElementsByTagName('row'), row => {
      const cells = {};
      for (const cell of Array.from(row.getElementsByTagName('c'))) {
        const v = cell.getElementsByTagName('v')[0]?.textContent ?? '';
        const type = cell.getAttribute('t');
        cells[cell.getAttribute('r').replace(/[0-9]/g,'')] =
          type === 's' ? strings[Number(v)] : type === 'inlineStr' ? cell.textContent : v;
      }
      return cells;
    });
    const headers = rows[0] || {};
    const column = label => Object.keys(headers).find(k => headers[k] === label);
    const basis = column('Est. Cost Basis (per share):');
    if (!basis) continue;
    const record = column('Record Type'), grant = column('Grant Number'), symbol = column('Symbol');
    const qtyCols = Object.keys(headers).filter(k => headers[k] === 'Sellable Qty.');
    if (!record || !grant || !symbol || !qtyCols.length) throw Error('Missing stock-plan columns.');
    function quantity(row) {
      const values = qtyCols.map(k => row[k]).filter(v => v != null && v !== '');
      if (values.length !== 1) throw Error('Ambiguous sellable quantity.');
      return number(values[0]);
    }
    const grants = new Map();
    for (const row of rows.filter(r => r[record] === 'Grant')) {
      if (!row[grant] || grants.has(row[grant])) throw Error('Missing or duplicate grant number.');
      grants.set(row[grant], {symbol:row[symbol], expected:quantity(row), counted:0});
    }
    for (const row of rows.filter(r => r[record] === 'Sellable Shares')) {
      const shares = quantity(row);
      if (!shares) continue;
      const parent = grants.get(row[grant]);
      if (!parent?.symbol) throw Error('Sellable lot has no matching grant.');
      positions.push({broker, symbol:parent.symbol, shares, cost:shares*number(row[basis]), currency});
      parent.counted += shares;
    }
    for (const g of grants.values()) {
      if (Math.abs(g.counted-g.expected)>0.000001) throw Error('Sellable lots do not reconcile with grant totals.');
    }
  }
  if (!positions.length) throw Error('No sellable share lots found in this workbook.');
  return positions;
}
