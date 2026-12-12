
# Calculatro

<img width="1280" height="640" alt="B · Pocket Calculator@1x" src="https://github.com/user-attachments/assets/f38edcbf-dfbd-4ccd-a189-71abfaaf7476" />

## Features
- Calculate the probability of getting a target hand (e.g. two pair, flush, straight, etc.) for a given discard selection.
  - Also supports the secret hands: five of a kind, flush house, and flush five.
- Calculate the probability of drawing specific card types (e.g. 2+ red seals, exactly 1 Lucky card, at most 3 face cards, etc.) for a given discard selection.
- Find the best discard for a target hand or card count, and select it in your hand.
- Exact odds, not simulations. While slow odds are worked out, an approximation may show, always marked with an asterisk.
- No cheating. The deck is exported by the mod to the app as a multiset: draw order is never leaked, and face-down cards, in hand or discarded, are hidden. All probabilities could be calculated by hand by the player, as all information needed to do so is already available in-game.
- Joker aware: probabilities are accurate when using Jokers like **Four Fingers**, **Shortcut**, **Smeared Joker**, and **Pareidolia**. See [docs/jokers.md](docs/jokers.md#rules-that-matter-to-calculatro).
- Boss blind aware:
  - Strikes out hands that can't score when facing **The Eye** or **The Mouth**.
  - Handles always having a card selected when facing **The Cerulean Bell**.
  - Averages probabilities over all possible 2-card discards when playing cards against **The Hook**.
  - Handles unknown face-down cards when facing **The House**, **The Wheel**, **The Fish**, or **The Mark**, *without* cheating by looking at face-down cards.
  - Handles always drawing 3 cards after play or discard when facing **The Serpent**.
  - Handles all boss blinds that debuff cards, like **The Pillar** and **The Plant**.
  - See [docs/blinds.md](docs/blinds.md) for more.

## Installation (Users)

You need:
- Windows or macOS (Proton uses the Windows build; native Linux isn't supported yet).
- [Balatro](https://www.playbalatro.com/) 1.0.1o-FULL.
- The [Lovely injector](https://github.com/ethangreen-dev/lovely-injector/releases), which loads mods into Balatro.

You don't need to install Python: the release comes with its own.

1. **Install Lovely** if you haven't already. Download the Windows zip from its
   [releases](https://github.com/ethangreen-dev/lovely-injector/releases) and put the DLL inside (`winmm.dll`, or
   `version.dll` in older releases) next to `Balatro.exe`. To find that folder in Steam, right-click Balatro, then
   **Manage** → **Browse local files**.
2. **Download Calculatro.** From the [latest release](https://github.com/sleeklymauler/Calculatro/releases/latest),
   download `Calculatro-<version>-windows.zip` (not "Source code").
3. **Extract it into Balatro's Mods folder.** Right-click the zip, choose **Extract All...**, and enter
   `%AppData%\Balatro\Mods` as the destination (that's `C:\Users\<you>\AppData\Roaming\Balatro\Mods`; create the
   `Mods` folder if it isn't there). You should end up with `Mods\Calculatro\lovely.toml`. Explorer suggests a
   folder named after the zip by default, which puts the mod one folder too deep for Lovely to find it.
4. **Launch Balatro.** Calculatro starts in the background with the game and closes with it. Start a blind and
   its panel appears above the deck.

### macOS

1. **Install Lovely.** Download the build for your CPU (`lovely-aarch64-apple-darwin.tar.gz` on Apple Silicon,
   `lovely-x86_64-apple-darwin.tar.gz` on Intel) from Lovely's releases, and put `liblovely.dylib` and
   `run_lovely_macos.sh` in the game's folder (Steam → Manage → Browse local files). Start the game with
   `./run_lovely_macos.sh` from Terminal; Lovely's README says Steam can't start it with Lovely on macOS.
2. **Download Calculatro.** From the latest release, download `Calculatro-<version>-macos-arm64.zip` on Apple
   Silicon or `Calculatro-<version>-macos-x86_64.zip` on Intel (not "Source code").
3. **Extract it into `~/Library/Application Support/Balatro/Mods`** (create `Mods` if it isn't there), so you
   end up with `Mods/Calculatro/lovely.toml`.
4. **Remove Gatekeeper's quarantine** if macOS refuses to start the bundled Python:
   `xattr -dr com.apple.quarantine ~/Library/Application\ Support/Balatro/Mods/Calculatro`. Until the release is
   signed and notarized, this is needed after each download.
5. **Launch Balatro with `run_lovely_macos.sh`.** Closing its Terminal window closes the game and the app.

Calculatro keeps its settings and log in `~/Library/Application Support/Balatro/calculatro_data` on macOS.

**Updating:** close Balatro, delete the `Mods\Calculatro` folder, and extract the new release as above.

Calculatro keeps its settings and log in `%AppData%\Balatro\calculatro_data`, so updating doesn't lose them.

**Uninstalling:** delete the `Mods\Calculatro` folder and the `calculatro_data` folder beside `Mods`. Leave the other
files in `%AppData%\Balatro` alone: they're Balatro's settings and saves.

### Troubleshooting

- **No panel in a blind:** check that Lovely is working (Balatro opens a console window next to the game when it
  is) and that the mod is at `Mods\Calculatro\lovely.toml`, not in a folder inside that.
- **The panel says "Waiting for app":** the app isn't answering. If it stopped, the mod starts it again within a
  few seconds.
- **The panel says "App didn't start":** the mod couldn't start the app, started it several times without an
  answer, or can't write its files to `%AppData%\Balatro\calculatro_data`. Errors go to `calculatro.log` in that
  folder; please include it if you [open an
  issue](https://github.com/sleeklymauler/Calculatro/issues), along with your Balatro and Lovely versions and any
  other mods you have installed.

## Usage

The panel sits above the deck while you play a blind (not in the shop, blind select, booster packs or menus,
nor while a played hand is scored). Press `C` to hide or show it.

### Choosing what to track

Press the `+` beside "CALCULATRO" to open the editor, and Done to go back to the odds.

- **Hands tab:** click a hand to track it, or click it again to stop. A target counts if you could play a hand
  Balatro scores as containing it (a Straight Flush counts as a Straight). With several targets, an "Any target"
  row shows the odds of hitting any of them.

<img width="426" height="240" alt="demo_hands" src="https://github.com/user-attachments/assets/2dd53a4e-fde8-4b8d-845d-c91baa92eab3" />

- **Cards tab:** build a card count to track: at least, exactly, at most or between two numbers of cards of any
  of a set of ranks (or a preset like Face, Even or Fibonacci), any of a set of suits, and a special: an
  enhancement (or any `Enhanced`), an edition (or any edition) or a seal (or `Sealed`), which `not` negates. A
  card count is about your hand after the draw: the cards you keep and the ones you draw. Your tracked counts are
  listed under the builder. Hover over one to see its full name and what it means, and press its pencil to load
  it back into the builder and change it (Add becomes Save).

<img width="426" height="240" alt="demo_cards" src="https://github.com/user-attachments/assets/98fa9f63-6a1c-4c38-9843-9a3c12490990" />

The `x` on a row stops tracking it. Targets last for the run (they're saved with it), and a new run starts with
none. The panel holds 3 columns of 6 rows; once it's full, the `+` is greyed out.

### Reading the odds

Select the cards you're thinking of discarding. Each hand row shows two odds: **Keep**, for your hand as it is,
and **Discard**, after discarding your selection and drawing. Card rows show only the odds after discarding.

- A discard's odds are green when they beat keeping the hand, and red when they're worse.
- Odds still being worked out for your latest selection are greyed out, and the title row says
  "Calculating...".
- With no discards left, the odds are for playing your selection instead, since you draw after that too. On your
  last hand nothing more is drawn, so there are no discard odds ('-').

### Approximate values

Most odds take a fraction of a second, but a few are slow to work out exactly: many face-down cards (The House),
or Four Fingers with Shortcut. While the app works on those, the panel may show an approximation, marked with an
asterisk:

- "80%+\*" or "<6%\*" is certain: the exact odds are somewhere in that range.
- "84%\*" is an estimate from a sample of the hands you could draw.

Hover over a marked value to see its range, where it comes from, and whether the exact odds are still coming.
The app gives up on the exact odds after 30 seconds, or when they'd need more than the memory limit (see
[Settings](#settings)), and then the approximation stays. A "?" is a value given up on with no approximation; its
popup says "Too slow". A value without an asterisk is always exact.

### Best discard

The green magnifier on a row (target hands, "Any target" and card counts) finds the discard with the best odds
for that row and selects it in your hand. The title row says "Searching..." while it looks.

- If several discards are equally good, the title row shows "1/n", and clicking again cycles through them.
- "Keep hand" means no discard does better than keeping your hand. Hover over it to see why: either nothing you
  could discard makes the target on the next draw, or keeping already gives the best odds.
- If the search takes over 30 seconds (or hits the memory limit), it answers from estimates instead, marked with
  an asterisk ("1/3\*", "Keep hand\*"). A discard it picks this way is always clearly better than keeping your
  hand, but it may not be the very best one. Hover over it for the details. If it can't even do that, the title
  row says "Too slow".

The magnifier only works while you're choosing cards and still have a way to draw before your last hand (a
discard, or a hand you can play as one).

### Face-down cards

Calculatro never looks at face-down cards: it treats each one as any card you haven't seen. When you sort your
hand by rank or suit, though, where a face-down card lands tells you something about it, and the odds use that,
as you could.

With **Face-down hints** turned on in the settings, hovering over a face-down card shows what it could still be,
like "6-8 ♥♦".

### Settings

The gear after the `+` opens the settings. Hover over a setting's name to see what it does. Settings are kept
across runs.

- **Face-down hints** (off by default): show what a face-down card could be when you hover over it.
- **Memory limit** (2 GB by default): the most memory the app may use for exact odds and searches, from 1 to
  8 GB, up to half your computer's memory. A higher limit lets more slow odds finish exactly rather than as
  approximations.
- **Cores used** (Auto by default): how many CPU cores the app may use, always leaving one for the game. More
  cores make slow odds and searches finish sooner. Auto uses a quarter of your cores, at most 4, so 1 on a PC
  with fewer than 8 cores; hover over the setting to see what it comes to on yours.

## Known limitations

- **Windows and macOS only.** Native Linux (and Linux without Proton) isn't supported yet.
- **Best discard looks one discard ahead.** It finds the discard with the best odds on the next draw, and doesn't
  plan for the discards and hands you have after that.
- **Other mods are untested.** Calculatro knows the base game's rules (Balatro 1.0.1o), so mods that add ranks,
  suits, enhancements, jokers or boss blinds may give wrong odds.
- **The slowest odds end as approximations**, marked with an asterisk, when the exact ones would take over 30
  seconds or more than the memory limit.
- **On one core** (Auto on a PC with fewer than 8 cores), a best-discard search slows down the odds being worked
  out beside it, so more of them may end as approximations.
- **Mouse only.** The panel's buttons and popups don't work with a controller, and the `C` hotkey can't be
  changed.

## Contributing

To run Calculatro from source, run the tests or change it, see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Calculatro is licensed under the [GNU General Public License v3.0](LICENSE).

It's a fan-made mod, not affiliated with or endorsed by LocalThunk or Playstack.
