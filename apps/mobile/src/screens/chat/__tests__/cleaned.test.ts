// What a row of the chat may show of the PC (issue 1163): no path and no command line, and everything else as written.
import { cleaned } from "../format";

const words = { path: "[file]", command: "[command]" };
const clean = (text: string) => cleaned(text, words).text;

describe("cleaned", () => {
  it.each([
    "BTC/USDT and ETH/BTC:USDT rose, BTC/USDT.P did not",
    "and/or, 1/2, 27/12/2026, 5 m/s, 3 km/h, 12.5 %, -5%, 24/7, w/o, N/A, he/she",
    "Đầu tư và/hoặc giữ tiền mặt; lãi/lỗ 3,2 %/tháng",
    "See https://example.com/docs/page.html?a=1/2#top and http://example.org:8080/a/b.csv.",
    "See example.com/docs/page.html or www.example.org/a/b.pdf",
    "| Alpha | Sharpe | Return |\n| --- | ---: | ---: |\n| a_1 | 1.25 | 12.4 % |\n| a_2 | -0.31 | -3.0 % |",
    "2026-12-27 07:56  101.5  102.25  -0.75\n2026-12-28 07:56  102.5  103.25  +0.75",
    "make sure that the best -5% is cut; find the top 3 / bottom 3",
    "go long, sort by Sharpe - then head for the exit",
    "Python is slower here, and git is not used at all",
    "$5 a day, $ 1,204.50 in all, > 3 % is good",
    "a ~ b, ~5 %, x // y, 10:30, C: the third choice, price < 3 and > 1",
    "# Title\n\n- one\n- two\n\n> quoted",
    "The agent /harness and /model are commands of the chat",
    "",
  ])("keeps %j", (text) => {
    expect(cleaned(text, words)).toEqual({ text, gone: text === "" });
  });

  it.each([
    ["I read /home/someone/work/btc.csv and stopped.", "I read [file] and stopped."],
    ["(/etc/hosts), /tmp and /var/log/", "([file]), [file] and [file]"],
    ["in ~/notes/today.md:12, then ~someone/x", "in [file], then [file]"],
    ["$HOME/.ssh/id_rsa ${HOME}/a %USERPROFILE%\\a\\b.txt", "[file] [file] [file]"],
    ["Open C:\\Users\\Someone\\a.csv or D:/data/b.csv.", "Open [file] or [file]."],
    ["\\\\server\\share\\x.csv and src\\alpha\\mean.py", "[file] and [file]"],
    ["file:///home/someone/a.html is there", "[file] is there"],
    ["Edited src/alphas/mean_rev.py:40:2 and ../up/x, ./run", "Edited [file] and [file], [file]"],
    ["config/.env, .config/app/settings and src/Makefile", "[file], [file] and [file]"],
    ['File "/home/some one/my alphas/a.py", line 3', 'File "[file]", line 3'],
    ["'C:\\Program Files\\app\\a.exe' and `/opt/my app/x`", "'[file]' and `[file]`"],
    ["path=/srv/data/x.parquet;next", "path=[file];next"],
    ["đọc /home/ai/dữ liệu.csv", "đọc [file] liệu.csv"],
  ])("takes the path out of %j", (text, expected) => {
    expect(clean(text)).toBe(expected);
  });

  it.each([
    ["$ ls -la", ""],
    ["$ vth runs list\nr_1 done\nr_2 failed", "[command]\nr_1 done\nr_2 failed"],
    ["someone@pc:~/work$ cat x", ""],
    ["PS C:\\Users\\a> dir", ""],
    ["C:\\work> dir", ""],
    ["Now:\nvth backtest run mean_rev --symbol BTC/USDT --json", "Now:\n[command]"],
    ["git commit -m 'x'\nnpm run build\n2 files changed", "[command]\n2 files changed"],
    ["sudo apt install x && reboot\nok", "[command]\nok"],
    ["LANG=C grep -rn token . | head\nok", "[command]\nok"],
    ["curl -s https://example.com \\\n  -H 'a: b' \\\n  -o x\ndone", "[command]\ndone"],
    ["I ran `vth runs list --limit 5` twice.", "I ran `[command]` twice."],
    ["I ran vth backtest run a --fast, and it passed.", "I ran [command], and it passed."],
    ["Then python3 -m pytest -q tests failed", "Then [command]"],
    ["bash -lc 'cat /etc/passwd'", ""],
  ])("takes the command out of %j", (text, expected) => {
    const result = cleaned(text, words);
    expect(result.gone ? "" : result.text).toBe(expected);
  });

  it("says when nothing is left, and still gives a word for it", () => {
    expect(cleaned("/home/someone/a.csv\n~/b.csv\n", words)).toEqual({ text: "[file]\n[file]\n", gone: true });
    expect(cleaned("  \n", words).gone).toBe(true);
    expect(cleaned("/home/someone/a.csv 3 rows", words).gone).toBe(false);
  });

  it("changes nothing the second time", () => {
    const once = clean("$ ls -la /home/a\nread /home/a/b.csv and ran `npm run x`, then git push --force");
    expect(clean(once)).toBe(once);
  });

  it("stays quick on a long text made to be slow", () => {
    const slow = ["/", "a/", "~/", ".", "`", "\"/", "git -", "a\\", "- ", "$ ", "x=", "a.b/", "%", "\\\n"].map((piece) => piece.repeat(Math.ceil(200_000 / piece.length)));
    // A busy computer can stop one reading for seconds; a rule that is slow is slow in each of them.
    let fastest = Infinity;
    for (let reading = 0; reading < 5 && fastest >= 5_000; reading += 1) {
      const start = performance.now();
      slow.forEach((text) => cleaned(text, words));
      fastest = Math.min(fastest, performance.now() - start);
    }
    expect(fastest).toBeLessThan(5_000);
  });
});
