# Wordle Coach

Wordle Coach is a web page that runs on your own computer, beside the real Wordle game. You tell it each word you played
and the colours you got. It then suggests the best next guess, explains why in plain language, and shows how any other
word you are thinking of compares.

It is a teaching tool, not a cheat sheet: every suggestion comes with the reasons, so you get better at the game.

![Wordle Coach after two guesses of the very first Wordle game (normal mode), suggesting CHARM as the third guess](docs/screenshot.png)

*The Coach after two guesses of the very first Wordle game, with its advice for guess three.*

This is a personal hobby project, shared as it is, with no warranty. It is unofficial: it is not connected to, or endorsed by,
The New York Times Company. Wordle is a trademark of The New York Times Company.

## Contents

1. [Install and start](#install-and-start)
2. [Using Wordle Coach](#using-wordle-coach)
3. [Ideas worth knowing](#ideas-worth-knowing)
4. [Tested starting words](#tested-starting-words)
5. [Word lists and data files](#word-lists-and-data-files)
6. [Privacy and internet use](#privacy-and-internet-use)
7. [Limits](#limits)
8. [For developers](#for-developers)
9. [Credits and licences](#credits-and-licences)

## Install and start

**Before you start (Windows):**

1. Install Python 3.10 or newer from https://www.python.org/downloads/. On the first screen of the installer, tick
   **Add python.exe to PATH** (or keep the "py launcher" option ticked).
2. Download this project: on its GitHub page press **Code**, then **Download ZIP**. Right-click the downloaded file and choose
   **Extract All**. Run the coach from the extracted folder, not from inside the ZIP.

On macOS or Linux you need Python 3.10 or newer too.

**Windows (easiest):** double-click **run_wordle_coach.bat**. The first time, it makes a private Python environment
(a `.venv` folder), installs what it needs (Flask, NumPy and the optional `wordfreq`), then downloads the two word lists (see below),
and opens your browser at http://127.0.0.1:5000. Close the black window to stop the coach. If an install is interrupted, run the file again. Windows may warn that the
file is from an "unknown publisher": choose **More info**, then **Run anyway**, if you are happy to trust it.

**Windows, from a terminal** (no need to "activate" anything, which PowerShell's security settings can block):

    py -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    .venv\Scripts\python.exe app.py

**macOS or Linux** (there is no .bat file for these):

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python app.py

Notes:

- **The very first start needs internet.** The two word lists (`data/answers.txt` and `data/guesses.txt`) are not included in this
  project. The first time you start it, the Coach downloads them from two public GitHub pages (see
  [Word lists and data files](#word-lists-and-data-files)). This happens once, and takes a few seconds. If it can't, it says so and
  stops: connect to the internet and start it again.
- `app.py` opens your browser by itself. Add `--no-browser` to stop that.
- The page always uses port 5000. If something else is using it, close that program first.
- In the other commands in this file (`python -m ...`), use the same Python as above (`.venv\Scripts\python.exe` on
  Windows, `.venv/bin/python` elsewhere), so Flask and NumPy are found.
- If the folder is in a cloud-synced folder (OneDrive, Dropbox...), the `.venv` folder syncs too. That is harmless, but slow
  the first time. You can delete `.venv` at any time. The .bat file makes it again.
- `wordfreq` is optional. Without it everything works, but the "common / fairly common / less common" labels are switched off.
- The coach remembers your game if you reload the page. **New game** clears it.
- The coach uses Flask's built-in server, which is meant for your own computer only. Don't change the address it listens on.
- To update later, download the project again (or use `git pull`). Keep your `data` folder if you want to keep your downloaded past answers.
- It was last tested with Python 3.13.

## Using Wordle Coach

1. Type the word you played into **Word you played**.
2. Click each letter until its colour matches what Wordle showed. Or type the colours into the small box:
   `g` green, `y` yellow, `-` grey. (If you use Wordle's high-contrast colours, orange is green and blue is yellow.)
3. Press **Add guess**. The coach updates. When many words are left it can take a few seconds. Click any past tile to fix
   a colour you got wrong.
4. Read **Best next guess**. It gives the suggested word, a plain-language explanation, and a "More technical detail" fold-out
   with the maths (bits of information, which measure how much a guess narrows down the answers, and expected words left).

Everything else on the page is optional:

- **Settings** (top of the page)
  - **Hard Mode:** advice is limited to guesses that reuse every green and yellow clue, like the NYT's Hard Mode.
  - **Answers used before:** how to treat answers the NYT has already used (see [Used-before words](#used-before-words)).
  - **Opening word:** how the coach picks your first word (see [Tested starting words](#tested-starting-words)).
  - **Real guesses only:** only suggest words that could be the answer. The Real guess or filler panel still shows both.
  - **Allow new words:** also consider words that are on none of the NYT's lists (see [New words](#new-words)).
  - **Treat any valid word as a possible answer:** counts all ~15,000 valid words as possible answers. The first analysis in
    this mode takes several seconds and a few hundred MB of memory, and the play-out of the rest of the game is switched off.
- **Random starting word:** for a challenge. Before your first guess, press **Give me a word** to get a random opener instead of the
  best one. Choose **A possible answer** (a word that could really be the answer) or **Any valid word (harder)** (any of the ~15,000
  words, most of them odd). Press **Use** to put it in the guess box, play it in Wordle, and enter the colours: the coach helps from
  your second guess. Asking again gives a different word and uses nothing up. See [Random starting word](#random-starting-word).
- **Letters left:** for players who want to think of the word themselves. Tick **Letters only (hide the Best next guess and Real guess or filler)** to see
  the letters that are still possible, most common first, with the share of the words still possible that contain each letter.
  Letters ruled out by grey tiles drop off, and the order changes as your colours narrow the words down. Green and yellow letters stay
  in the list, coloured to match your board. A closed fold-out, **Where in the word?**, has a second table of the most common letters for each place (1st letter to 5th
  letter), which uses your green and yellow clues too. It gives no word suggestions. Untick the box and the two panels come back. The other cards
  below (for example **Top guesses compared**) are not hidden and still show words.
- **Check my own guess:** type any word to compare it with the coach's pick. It works before your first guess too, so you can
  test a starting word. It ignores the Real guesses only setting, because it can rate any word.
- **Best next guess**, under the explanation:
  - A line says how common the word is in everyday English (from `wordfreq`) and where it stands with the NYT: on the answer
    list and not used yet, used before (with the date), or on no NYT list.
  - A **word trap** warning appears when many likely answers differ in just one letter (see [Word traps](#word-traps)).
  - If no word fits your colours, the coach tries changing one tile at a time (newest guess first) and offers the changes that
    leave words, for example "HOMIE, letter 4 (I): yellow → green". Press **Apply** to accept one.
  - Once about 90 or fewer words are left, an odds box shows the chance this guess wins outright, the chance of finishing by each
    later guess if you follow the coach, and the chance of needing more than 6. These come from the coach playing every remaining
    answer, weighted by likelihood. They are the coach's own figures, not the official bot's. When new words are in play they are estimates.
- **Real guess or filler?** shows the best word that could be the answer beside the best word that can't, and which to play.
  It is hidden when the best real guess has a 50% chance or better of winning, because then you simply go for the win.
- **Top guesses compared** lists the best 10, 20 or 50 guesses. Click a row (or press Enter on it) to switch the explanation to
  that word, with a "Back to ..." link to return. The columns:
  - **Bits:** how much the word tells you. **Avg left** and **Worst:** how many answers it typically, and at worst, leaves.
  - **Type:** real guess or filler.
  - **Chance of winning:** the chance the word is the answer right now.
  - **Past NYT answer:** "Not used yet", "Used 10 Jan 2025 (22 months ago)" or "Not on answer list".
  - **Everyday English:** how common the word is, if you would rather play a familiar one.
  - **Check by play-out** (button under the table, only while many words are left): see below.
- **How the colours would split the answers** shows the biggest groups of answers each colour result would leave.
- **Possible answers left** sorts what remains into likely, used before, and new words.
- **Tested starting words** (empty board only): the replay results behind the opening-word advice.
- **Look up a word** and **Anagrams**: meaning, pronunciation and other words made from the same letters, for any word you type
  (see [Meaning and pronunciation](#meaning-and-pronunciation)).
- **Word lists** (bottom of the page): check for updates and download past NYT answers (see [Word lists](#word-lists-and-data-files)).

### Check by play-out

While many words are left, the Top guesses table is ordered by how much each word tells you. The **Check by play-out** button
re-ranks the top 20 by playing the rest of the game out for every possible answer after each word, then ordering them by the average
number of guesses needed to finish. It takes a few minutes (about 2.5 minutes in a test, and it stops after 4 minutes and says so),
so it only runs when you ask. It shows the best eight, and says whether play-out agrees with the coach's pick. It never changes the
coach's own advice. Only words on the NYT lists count as possible answers, as the WordleBot does. When few words are left, the table is
already ranked this way and the button does not appear.

In a test position the gain from the best play-out word was about 0.02 of a guess, which is small. Across a sample of games the
average gain was about 0.01 of a guess per game.

## Ideas worth knowing

### Real guess or filler?

- A **real guess** is a word that could be the answer, so it can win outright.
- A **filler** can't be the answer. It is played only for the information it gives, usually to split a group of look-alike words
  (the classic case is the `_IGHT` trap: EIGHT, FIGHT, MIGHT, NIGHT, RIGHT, SIGHT, TIGHT, WIGHT).
- "Filler" describes the word *in this position*, not the word itself. It is often an ordinary, even common, word that your colours
  already rule out (for example STONE after a yellow E in the last place). The filler card then says "A real word, but your clues
  rule it out as the answer".
- A new word that is technically possible but has under a 1 in 1,000 chance (for example MAROR) is also called a filler, because in
  practice it is played only for what it tells you. The official WordleBot treats such words the same way (it shows them at 0%).
- When one word is over 99% likely, the coach says it is almost certainly the answer and does not show the filler card.
- The panel ends with a neutral **Your choice** line that puts the two side by side: the real guess's chance of winning now and how
  many words it typically leaves if it misses, against the filler's split. Both are reasonable. The coach says which it leans to,
  and why.
- **Too close to call.** When the real guess is only a hair ahead of the best filler and its chance of winning is under 5%, neither
  card is marked as the coach's pick. Both get a "too close to call" flag. A real guess with a better chance, or one that is clearly
  better on both information and words left, is still marked as the pick.

### How the coach decides

- **Many words left:** it compares information (bits). Early on, information matters most.
- **60 words or fewer (30 when new words are among them):** it also plays out the rest of the game for both options and reports
  the average number of guesses to finish. These averages count each remaining word by how likely it is, and assume you follow the
  coach's advice afterwards. With more than 30 words when new words are in play, the figures count only the words on the NYT lists
  and are marked "listed words only". For the `_IGHT` trap, the best filler finishes in about 2.4 guesses against about 2.9 for the
  best real guess.
- **Two words left:** just guess one. The panel is not shown, because the real guess wins at least half the time.
- **Ordering by expected guesses.** When 60 or fewer words on the NYT lists are left, the coach re-orders its eight best-scoring
  guesses, plus the four best real guesses, up to four equally good fillers (the most familiar ones) and the best real guess and
  filler, by how many guesses each needs to finish on average. The official WordleBot ranks the same way when few words remain. It
  matches the bot's own "expected steps" figures (0.98 for RANDY and 1.22 for NADIR in one game).
- A real guess gets a 0.02 tie margin: the coach prefers it unless a filler is expected to save more than 0.02 guesses. If your own
  guess is within a few hundredths of a guess of the best, treat them as a tie.
- When several fillers need the same expected guesses, the more familiar word is listed first (needs `wordfreq`).
- Guesses that Hard Mode does not allow stay below the legal ones, and a word you have already played is never offered.

The play-out is the coach's own judgement, not a proven best. It optimises the *average*, so with several look-alike words it
sometimes takes the gamble of a real guess. In a 300-game self-play test (start word SALET), the average was 3.393 guesses without
the play-out and 3.397 with it: no real difference. That test was made before the re-ordering above and has not been repeated.
The play-out's value is in explaining the trade-off, not in winning more games.

### Word traps

A **word trap** is a family of remaining answers that differ in just one letter position, such as `_IGHT`, `_OUND`, `_ATCH`,
`_OWER`, `SHA_E` or `_UMPY`. Once the other letters are known, trying them one at a time can use up every guess you have left.
When such a family is at least half of the likely answers left, and has four or more words (or as many words as you have guesses
left), a warning appears at the top of **Best next guess**. It shows:

- the pattern and the words, how many guesses one-by-one play could take, and how many you have left;
- **the way out:** the coach's pick if it already tests several of the varying letters at once, otherwise the most familiar unplayed
  word that would. In Hard Mode it tells you each guess can test only one of them, because every guess must keep the letters you have
  found;
- a tip for next time: play a word with several of the varying letters before you lock in the rest of the pattern.

Only likely answers count, so odd new words do not set it off. The warning explains the risk. It does not change which word the
coach recommends. A letter that is also in the shared part of the pattern (the T in `_IGHT`) is not counted as testable.

### Used-before words

Since February 2026 the NYT can repeat old answers. By early November 2026, about 30 repeats had been reported in roughly 284
puzzles (about 1 day in 10). So a used word is *possible but less likely*, not impossible. The **Answers used before** setting
(it needs the past-answers download) offers:

- **count as less likely** (default): each used word is weighted by how long ago it was used;
- **count the same**;
- **rule out (risky)**. If this leaves no answers, the coach falls back to the full list and says so.

The default copies what the official WordleBot appears to do with "use knowledge of past solutions" on. From about two dozen words
in its screenshots: a word used in the last ~500 days (1.4 years) has almost no chance, the chance climbs in a straight line, and a
word used 1,600 or more days (4.4 years) ago counts as fresh again. (GOUGE, Oct 2021, and MOVIE, Mar 2022, were full weight; EVERY,
Mar 2023, about three quarters; RECUR, Sep 2024, about a quarter; DRONE, May 2025, about zero.) The line is within about 1% of a
fresh word's weight of every reading, but it is an estimate from a small sample, not a published figure. Because several openers
(RAISE, TARSE, SATER) are near-ties, this weighting can change which one comes out "best".

### New words

The NYT's own answer lists are out of date. As at November 2026, of the 1,973 past answers, 78 were not on the original list (49 of
them in 2026, about 1 answer in 7), for example KARAT, DRECK and MOXIE. The WordleBot says it considers about 3,209 possible
solutions, so roughly 800 more words are still to come, and the coach cannot know which.

So once your colours leave 250 or fewer listed words, the coach also considers valid words that are on no list, each counted as far
less likely than a listed word. **Allow new words** turns this off. They also appear when nothing on the lists fits, or if you tick
"Treat any valid word as a possible answer".

How much less likely depends on how familiar the word is. Against the bot's list for one position, about 30% of fitting words that
are fairly familiar (MOXIE, XENON, EBOOK) were real answers, against under 1% of strings like MOBIE. So familiar words get several
times the weight of obscure ones. These rates are a small-sample estimate. They are not strictly rising: the very commonest unlisted
words get a lower rate than the fairly familiar ones, as the rate table was originally set (see `NEW_WORD_RATE` in `engine.py`).
Two more adjustments apply:

- Words much commoner in French, Spanish, Italian or German than in English (COMME, HOMME, POMME, REINE) are treated as foreign and
  count for a tenth as much.
- A small model (`answerlike.py`) nudges each unlisted word up or down, between half and double, by how much it *looks like* an
  answer (the NYT's list leaves out most plurals, past tenses, names and obscure words). Trained without the 78 newer answers, it
  ranks them well above chance (a score of about 0.91, against about 0.83 for plain familiarity, where 0.5 is a coin toss and 1 is perfect). It cannot separate MOXIE from OZZIE, and
  names like HENRY still score high.

Familiarity comes from `wordfreq`, a general word-frequency list built from books, news, subtitles and web text, not from Wordle.
The overall weight for new words is an estimate, not an NYT figure.

Why membership in the answer list matters more than word frequency: very common words (YEARS, TIMES, BASED...) are valid guesses
but are not answers, because the answer list leaves out most plurals and past-tense forms. In the downloaded lists only about 0.6% of
answers end in a single S, against about 34% of the other valid guesses.

### Likely and unlikely answers

The coach sorts the remaining words into three groups:

- **Likely:** on the answer list and not used by the NYT yet. If `wordfreq` is installed, each has a familiarity label (common /
  fairly common / less common). The label is a hint for people, **not** a probability, and the coach's maths does not use it.
- **Used before:** answers the NYT has already used (see above).
- **New words** (shown as "Unlikely" in the list): valid words on none of the coach's lists (see above).

### Meaning and pronunciation

Under **Best next guess**, open **Meaning and pronunciation**, or use the **Look up a word** card, for any word you type or paste.

- Meanings come from Princeton WordNet 3.0 and the American pronunciation from the CMU Pronouncing Dictionary, both stored in
  `data/dictionary.json`, so this works offline. About 7,850 of the 14,855 valid guesses have an entry (about 6,700 have a meaning).
  The rest are mostly Scrabble-only words, names or very new words.
- The pronunciation is spelled the way it sounds (TARPS is "tahrps", with the loud syllable in capitals). The technical phonetic
  symbols are tucked away.
- **There is no Australian or UK pronunciation text.** No free offline dictionary has one, and the coach does not make one up
  from rules.
- **Computer voice** buttons speak the word with your computer's own text-to-speech voice (Australian or American if installed; on
  Windows, add voices under Settings, Time & language, Speech). It is a synthetic voice, so unusual words may be off.
- For a word with no offline entry, **Look up online** sends just that word to the free dictionaryapi.dev service. It never does this
  unless you press the button. When that service has recordings of real speakers, they appear as **Australian / British / American
  recording** buttons. If it has no meaning (it lacks words such as SALET), the same button then asks Wiktionary.

### Anagrams

The **Anagrams** card lists the other valid Wordle words made from exactly the same letters as any 5-letter word you type, marked as
a possible answer (not used yet), a possible answer (used before), or not on any NYT list. Under **Best next guess**, an **Anagrams**
fold-out shows the same list for the suggested word, with the count in its title so a trap is visible before you open it. These are the
classic Hard Mode traps.

### Random starting word

The **Random starting word** card (shown before your first guess) is for players who want a harder game than the best opener gives.

- **A fair draw.** Every word that is allowed has exactly the same chance. With the possible answers that is 1 in about 2,393;
  with every valid word it is 1 in about 14,855. The draw uses your operating system's own random numbers
  (`secrets.SystemRandom`), not a seeded generator, and it picks without favouring any word.
- **A cooldown.** The coach keeps the last **365** random words you actually played, in `data/random_openers.json`, and leaves them out.
  So at least 365 other starting words must be played before a word can be offered again. One list covers both choices, because
  every possible answer is also a valid word. Over a long run every word still turns up equally often.
- **What that means in practice.** With no list, a repeat is quite likely sooner than people expect: even odds by about the 58th word
  from the possible answers, or about the 144th from every valid word. (It is the same surprise as two people in a room sharing a
  birthday: repeats arrive earlier than you would guess.) With the 365 list, no repeat comes
  before the 367th word, and even odds only arrive at about the 419th (possible answers) or the 507th (every valid word).
- **Asking is free.** A word only counts as played when you enter it as your first guess. Press **Give me another word** as often as
  you like.
- **Switch the list off.** Untick **Don't offer my last 365 starting words again** to ignore the list and keep nothing. Deleting
  `data/random_openers.json` clears it. A missing or damaged file is simply treated as an empty list.
- **Words you never want offered.** Make `data/random_exclude.txt` with one word per line (lines starting with `#` are notes). Those
  words are never drawn. Notepad or PowerShell can save the file; either way works. The valid-word list includes some rude and obscure words, so this is the place to remove any you dislike.

## Tested starting words

On an empty board the coach can pick your first word by *testing* it. `tools/opener_replay.py` plays every answer with each candidate
opener, using the coach's own play, and `--record` saves the result in `data/opener_replay.json`. The **Opening word** setting then offers:

- **best average (tested)** (default): the opener that needed the fewest guesses on average;
- **safest (fewest losses)**: the opener that lost the fewest games (more than 6 guesses), then needed 6 guesses least often, then
  has the lowest average;
- **most information**: ranks by the information score alone.

A saved run is included. It was made on 22 November 2026 (normal mode) and 17 November 2026 (Hard Mode), with 2,995 answers: the
answers the author's copy counted then, which included past NYT answers and the WordleBot's list that a new copy does not have. So
treat its numbers as a guide. **If the file is deleted or damaged**, all three choices give the same word (the one with the most
information) and the Tested starting words card is hidden.

About "safest": only a handful of games out of about 3,000 are lost, so ties are common. In the normal-mode run, five openers tied on
2 lost games, and the tie-break chose RANTS, whose average was about 0.06 guesses worse than the best word's. Treat "safest" as a small
difference. It matters more in Hard Mode, where openers lose more games (about 11 to 38 each in the tested run). The table shows the
lost counts so you can judge for yourself.

The **Tested starting words** card is one table built from the saved run. It follows the **Hard Mode** tick: ticked, the table and the
opening word come from the Hard Mode run; unticked, from a normal-mode run. If only a Hard Mode run has been saved, normal mode opens
with the best Hard Mode average and the card says so. With no Hard Mode run, nothing is shown in Hard Mode. For each mode, the newest
run made with the default settings is used (exact play, "used before" knowledge on); if there is none, the newest run for that mode.

The run is a dated snapshot. It plays the answer set the coach used at the time, and it is still used for the opening word when answers
are added later. In Hard Mode the best opener by information is not always the best one to play, because later guesses must reuse every
clue and can get stuck choosing between look-alike words. The replays use the coach's play, not yours or the WordleBot's, and only the
words that were tested are listed.

**Making a run.** Use every core you have, in batches if you like. A later run with the same settings and answer count is merged into
the saved one, so one new word can be added on its own. If the answer count has changed, the new run replaces it.

    .venv\Scripts\python.exe tools\opener_replay.py salet least slate stale lance --record

One word takes about 12 to 15 minutes however many cores there are. The cores let several words run at once (43 words took about
9 hours on 16 cores). Options:

- `--normal` replays normal mode (any guess allowed, which is how the WordleBot scores openers) instead of Hard Mode. A normal-mode run
  is kept apart from the Hard Mode one.
- `--knowledge off` gives every answer equal weight.
- `--date YYYY-MM-DD` gives every batch of a long run the same day for working out how long ago each answer was used. Otherwise a run
  that goes past midnight moves on a day between batches.
- `--mode`, `--workers`, `--step` and `--out` are described at the top of the file.

`run_replay_normal.bat` does all 43 words in normal mode with `--date` set, and `run_replay_hard.bat` does all 43 words in Hard Mode.

Each word saves its average, its **games lost** (more than 6 guesses), its **longest game** and the whole breakdown of guesses used.
The average counts each answer by how likely the coach thinks it is. Games lost, longest game and the breakdown are plain counts of
answers. A run made before these details were kept has averages only; run those words again to add them.

The table has **click-to-sort headings**: click once to sort (best first), again to reverse, a third time to return to the usual order.
They also work from the keyboard. Sorting only reorders the display. Hover over a word to see how many answers needed 2, 3, 4... guesses.
The table also shows **Win by guess 2**, two ways: with every answer equally likely (the figure usually quoted), and with the coach's
weights. It is the chance of finishing in two guesses or fewer: the opener itself, or the most likely answer in the colour group the
opener leaves. With every answer equally likely it is simply the number of different colour patterns the opener can produce, divided
by the number of answers. These two columns are worked out on the answers the coach counts today, and measure something different
from the average.

## Word lists and data files

| File | What it is |
|---|---|
| `data/answers.txt` | *Downloaded on the first start, not included:* 2,309 possible answers (the original Wordle list). With the words in `data/bot_solutions.txt` the coach works with 2,393. Past NYT answers, if downloaded, are added too. |
| `data/guesses.txt` | *Downloaded on the first start, not included:* the accepted guesses. With the answers, 14,855 valid words. |
| `data/bot_solutions.txt` | Words read off the official WordleBot's solution lists (from screenshots) that the NYT lists above lack (RANGY, FAKIR, MOXIE and others). They count as possible answers. To add a word, put it on a new line. |
| `data/dictionary.json` | Meanings and American pronunciations (WordNet and CMU), for offline lookup. |
| `data/nyt_past_answers.json` | *Made by the page:* earlier NYT answers. Not included. |
| `data/nyt_bot_list.txt` | *Optional, not included:* the WordleBot's answer list (see below). |
| `data/opener_replay.json` | The saved starting-word replays (made on 15 to 22 November 2026 with `tools/opener_replay.py`). It is included so the opening-word advice works at once. New runs you make are added to it. |
| `data/random_openers.json` | *Made by the page:* the last 365 random starting words you played. Yours alone, and kept out of the repository. |
| `data/random_exclude.txt` | *Optional, not included:* words you never want the random starting word to offer. |
| `data/meta.json`, `data/backups/` | *Made by the page:* update records and backups. |

The word lists came from public GitHub lists (see [Credits](#credits-and-licences)). The NYT has edited its lists since launch.
**Check for word list updates** (the Word lists card at the bottom of the page) compares your files with those two GitHub lists and shows
what differs. Nothing changes until you press **Apply**, and the newest 10 backups of each file are kept in `data/backups/`. These lists
may not follow every NYT edit, so "no changes" does not prove they match the NYT's current lists. You can change the source addresses
in `wordle_coach/updater.py` (`SOURCES`).

**Download past NYT answers** fetches each earlier day's answer from the NYT, one request at a time, so the coach can tell you which
words are fresh and which have been used before. (The NYT used to say it never repeated answers; that stopped in February 2026, so
this list is now a guide, not a hard rule.) It never asks for today's answer or later. The first download takes several minutes
(about 2,000 days, 40 at a time with a short pause). Stopping or closing the page is safe: progress is saved and the next run carries
on. It has worked against the live NYT site; if it ever reports an error, the NYT's data format may have changed.

**`data/nyt_bot_list.txt`** is the answer list the official WordleBot works from: about 3,000 words (the bot says it considers 3,209
solutions; the list leaves out the regular past-tense forms, which the bot rates under 0.1%). Words on it that the NYT lists above lack
are treated as possible answers. Because a word on no list at all then becomes rarer, the weight given to "new words" drops
(`NEW_SHARE_WITH_LIST` in `engine.py`). Checked against a past-answers file, a June 2026 copy of this list already held 162 of the 164
answers used after it (including 37 of the 39 that none of the other lists had, such as MOXIE and KARAT). **It is not included**,
because its source is a third-party reconstruction with no licence (see [Credits](#credits-and-licences)). To use it, save that file's
words one per line as `data/nyt_bot_list.txt`. Without the file nothing changes.

Some of the tests assume only the files that are included. With your own optional files installed (past answers, the bot list), a few
position-specific tests can give different results, because those files change which words fit.

## Privacy and internet use

- The coach runs on your computer and only answers requests addressed to `127.0.0.1` or `localhost`. It refuses requests that are not
  JSON, so other websites open in your browser can't drive it.
- Nothing you enter leaves your computer, except when you press one of these buttons:
  - **Check for word list updates** (downloads two public word lists from GitHub);
  - **Download past NYT answers** (asks the NYT for earlier days' answers, never today's);
  - **Look up online** (sends just the one word to dictionaryapi.dev, and to Wiktionary if needed).
- The very first start downloads the two word lists from GitHub (once; see [Install and start](#install-and-start)).
- Your random-starting-word list (`data/random_openers.json`) is only a file on your computer. It is never sent anywhere.
- Everything else works with no internet.

## Limits

- The suggestions come from the coach's own maths and assumptions. They are very good, not proven best.
- The weights for used-before words and new words are estimates from small samples, not NYT figures.
- The tested starting words assume the coach's own play, not yours.
- The coach's pick can differ from the official WordleBot's. Where it does, the reasons are shown, and the coach does not copy the
  bot just because it is the bot.
- Without `wordfreq`, the familiarity labels and some tie-breaks are switched off.
- Rare or brand-new answers can still surprise it.

## For developers

| File | What it does |
|---|---|
| `wordle_coach/engine.py` | The solver: colour rules, candidate filtering, entropy ranking, Hard Mode. Start here. |
| `wordle_coach/explain.py` | Turns the numbers into plain-English and technical explanations. |
| `wordle_coach/likelihood.py`, `familiarity.py` | Likely / used / unlikely grouping; optional `wordfreq` familiarity labels. |
| `wordle_coach/traps.py` | Spots word traps and writes the warning. |
| `wordle_coach/answerlike.py` | Scores how much an unlisted word looks like a Wordle answer (needs `wordfreq`). |
| `wordle_coach/words.py` | Loads the word lists, including `data/bot_solutions.txt` and the optional `data/nyt_bot_list.txt`. |
| `wordle_coach/openers.py` | Reads the saved starting-word replays and works out the opening word and Win by guess 2. |
| `wordle_coach/dictionary.py`, `tools/build_dictionary.py` | Meaning and pronunciation lookup, and the script that builds `data/dictionary.json`. |
| `wordle_coach/randomopener.py` | The random starting word: a fair draw and the 365-word cooldown list. |
| `wordle_coach/updater.py` | Downloads the two word lists on the first start, checks for word-list changes, and downloads past NYT answers. |
| `wordle_coach/selfplay.py` | Lets the solver play itself: `python -m wordle_coach.selfplay --n 300 --hard` (add `--refine` to include the play-out when few words remain; slower). Results depend on the answer list, so figures quoted here may not reproduce exactly. |
| `tools/opener_replay.py` | Replays whole games for each opening word on all CPU cores and reports the average guesses. |
| `app.py`, `templates/`, `static/` | The Flask web page. |
| `tests/` | The tests (see below). |

**Tests:** `python -m unittest discover -s tests` (or `python -m pytest tests` if you have pytest). The full set takes about four
minutes. Set the environment variable `WC_QUICK=1` to skip the four slowest tests and finish sooner. The tests need the two word lists: if they are missing, the tests download them first (needs internet).

**Rebuilding the dictionary:** `pip install cmudict`, then `python tools/build_dictionary.py <folder holding WordNet's data.noun etc.>`.

## Credits and licences

- **Word lists.** They are not included in this project. On the first start, the Coach downloads `data/answers.txt` from
  3Blue1Brown's `possible_words.txt` (github.com/3b1b/videos) and `data/guesses.txt` from tabatkins/wordle-list
  (github.com/tabatkins/wordle-list), straight to your computer. Those lists belong to their authors and keep their own terms.
- **WordGamesBot.** The optional `data/nyt_bot_list.txt` is made from `WordLists/NYT/Answers.js` in
  `WordGamesBot/wordgamesbot.github.io` on GitHub (a fork of `ybenhayun/wordlebot`). It shows which words the NYT's own WordleBot treats
  as possible answers. That repository has no licence, so the list is not included here.
- **WordNet 3.0** (meanings): Copyright 2006 by Princeton University. All rights reserved. Used under the WordNet licence
  (https://wordnet.princeton.edu/license-and-commercial-use).
- **CMU Pronouncing Dictionary** (pronunciations): Carnegie Mellon University.
- **wordfreq** (everyday-English labels): a Python package of word frequencies built from many sources.
- **dictionaryapi.dev** and **Wiktionary** (text under CC BY-SA): used only when you press **Look up online**.
- **Background reading** on the ideas (no code or data was taken from any of them):
  - 3Blue1Brown, "Solving Wordle using information theory", and its follow-up correction video;
  - ACME Labs (BYU), "Information Theory and Wordle", https://labs.acme.byu.edu/Volume3/InformationTheory/InformationTheory.html;
  - Chao-Lin Liu, "Using Wordle for Learning to Design and Compare Strategies", IEEE Conference on Games 2022 (arXiv:2205.11225).
- **Wordle** is owned by The New York Times Company. This project is not affiliated with it.

Wordle Coach's own code is released under CC0 1.0 (public domain), as set out in the `LICENSE` file. That does not cover the data files and
libraries described above, which keep their own licences (see `NOTICE.md`).

Wordle Coach was built by its author together with Claude, an AI assistant made by Anthropic.
