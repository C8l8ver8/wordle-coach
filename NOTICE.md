# Third-party notices

Wordle Coach includes or uses the work of others. This file keeps the notices that their licences ask to travel with copies.
It is not legal advice. Wordle Coach's own code is released under CC0 1.0 (see `LICENSE`); that does not cover the third-party
material below.

Wordle Coach is an unofficial tool. It is not affiliated with, or endorsed by, The New York Times Company. Wordle is a trademark
of The New York Times Company.

## Meanings: Princeton WordNet 3.0

`data/dictionary.json` holds short meanings taken from WordNet 3.0. WordNet's licence follows in full.

```
WordNet Release 3.0

This software and database is being provided to you, the LICENSEE, by
Princeton University under the following license.  By obtaining, using
and/or copying this software and database, you agree that you have
read, understood, and will comply with these terms and conditions.:

Permission to use, copy, modify and distribute this software and
database and its documentation for any purpose and without fee or
royalty is hereby granted, provided that you agree to comply with
the following copyright notice and statements, including the disclaimer,
and that the same appear on ALL copies of the software, database and
documentation, including modifications that you make for internal
use or for distribution.

WordNet 3.0 Copyright 2006 by Princeton University.  All rights reserved.

THIS SOFTWARE AND DATABASE IS PROVIDED "AS IS" AND PRINCETON
UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES, EXPRESS OR
IMPLIED.  BY WAY OF EXAMPLE, BUT NOT LIMITATION, PRINCETON
UNIVERSITY MAKES NO REPRESENTATIONS OR WARRANTIES OF MERCHANT-
ABILITY OR FITNESS FOR ANY PARTICULAR PURPOSE OR THAT THE USE
OF THE LICENSED SOFTWARE, DATABASE OR DOCUMENTATION WILL NOT
INFRINGE ANY THIRD PARTY PATENTS, COPYRIGHTS, TRADEMARKS OR
OTHER RIGHTS.

The name of Princeton University or Princeton may not be used in
advertising or publicity pertaining to distribution of the software
and/or database.  Title to copyright in this software, database and
any associated documentation shall at all times remain with
Princeton University and LICENSEE agrees to preserve same.
```

## Pronunciations: CMU Pronouncing Dictionary

`data/dictionary.json` also holds American pronunciations taken from the CMU Pronouncing Dictionary. Its licence follows in full.

```
Copyright (C) 1993-2015 Carnegie Mellon University. All rights reserved.

Redistribution and use in source and binary forms, with or without
modification, are permitted provided that the following conditions
are met:

1. Redistributions of source code must retain the above copyright
   notice, this list of conditions and the following disclaimer.
   The contents of this file are deemed to be source code.

2. Redistributions in binary form must reproduce the above copyright
   notice, this list of conditions and the following disclaimer in
   the documentation and/or other materials provided with the
   distribution.

This work was supported in part by funding from the Defense Advanced
Research Projects Agency, the Office of Naval Research and the National
Science Foundation of the United States of America, and by member
companies of the Carnegie Mellon Sphinx Speech Consortium. We acknowledge
the contributions of many volunteers to the expansion and improvement of
this dictionary.

THIS SOFTWARE IS PROVIDED BY CARNEGIE MELLON UNIVERSITY ``AS IS'' AND
ANY EXPRESSED OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO,
THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR
PURPOSE ARE DISCLAIMED.  IN NO EVENT SHALL CARNEGIE MELLON UNIVERSITY
NOR ITS EMPLOYEES BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL,
SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT
LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE,
DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY
THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT
(INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
```

## Word lists

- The two main word lists are **not part of this repository**. The first time Wordle Coach starts, it downloads them from GitHub
  to the user's own computer, so nothing from them is redistributed here:
  - `data/guesses.txt` is made from the list in the `tabatkins/wordle-list` repository (MIT licence);
  - `data/answers.txt` is made from `possible_words.txt` in the `3b1b/videos` repository. That repository says its contents are
    intended for 3Blue1Brown's videos, so check its terms before you reuse the list yourself.
- `data/bot_solutions.txt` lists words read by hand from the official WordleBot's own displays.

## Network use (first start, and only when you press a button)

- The first start downloads the two lists above from GitHub (once, when they are missing). The "Check for word list updates" button downloads them again.
- "Download past NYT answers" asks the New York Times website for earlier days' answers.
- "Look up online" sends one word to dictionaryapi.dev and, if needed, to Wiktionary (text under CC BY-SA).

## Not included

- `wordfreq` (everyday-English labels) is installed by pip and is not part of this repository.
- `data/nyt_bot_list.txt` (optional) is built from `WordLists/NYT/Answers.js` in `WordGamesBot/wordgamesbot.github.io`, which has
  no licence. It is not included.
