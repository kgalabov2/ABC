"""Build the form tables (conjugation, declension) shown on word cards: app/src/main/assets/forms_<code>.tsv.

Usage:
  python3 -I tools/build_forms.py bg <kaikki Bulgarian .jsonl> [--skipped <file>]
  python3 -I tools/build_forms.py de <kaikki German .jsonl> [--skipped <file>]
  python3 -I tools/build_forms.py ja <kaikki Japanese .jsonl> <JMdict_e.gz> [--skipped <file>]

Covers the verbs, nouns and adjectives of vocab_<code>.tsv (the levels) and words_<code>.tsv (the Essentials),
keyed by the card's word, with the forms a beginner uses:
  de  verbs: present (ich … sie/Sie), past (Präteritum), perfect (hat gemacht / ist gegangen: the auxiliary the
      card's sense takes, both only when nothing decides), imperative (du, ihr); nouns: singular, genitive and
      plural with their articles; adjectives: comparative and superlative. Verbs used only with sich get none.
  bg  verbs: aspect, present and past (aorist) for every person; nouns: gender, singular, definite (masculine: full
      and short article), plural, plural definite, count form (not for people); adjectives: masculine, feminine,
      neuter, plural. Forms are written without stress marks; the reading is Wiktionary's transliteration with the
      stress mark, as in vocab_bg.tsv.
  ja  verbs: polite and plain present, negative, past and past negative, て-form, potential (transitive verbs, when
      it cannot be read as another verb); い-adjectives: present, negative, past, past negative, て-form;
      な-adjectives: だ, じゃない, だった, じゃなかった. Kana only, with Hepburn romaji (macrons, as in vocab_ja.tsv).

A card's word is looked up the way tools/build_vocab.py chose it (the same entry and part of speech: German
"essen" the verb, "das Essen" the noun; the first of two Bulgarian nouns spelled the same), checked against the
card's meaning, gender, article and stress. Forms Wiktionary marks as rare, archaic, dialectal, colloquial,
regional and the like are left out. A word whose entry or forms are unclear gets no table rather than a guessed
one (a table that contradicts itself or the card, a reflexive verb whose table lacks the pronoun), and so does a
spelling that two cards use for different words (Bulgarian син "son" and син "blue"). Japanese forms are made from
the verb or adjective class (JMdict, as for the card) and kept only when the word's Wiktionary entry confirms them.
Prints how many words got a table and why the others did not (all of them, one per line, with --skipped).

Output, UTF-8: two comment lines, then word, section, label, form, reading; a word's rows together, sections and
rows in display order. Source: English Wiktionary via kaikki.org (CC BY-SA); JMdict (EDRDG) for Japanese classes.
"""
import collections, gzip, json, os, re, sys, unicodedata
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_vocab as bv  # noqa: E402  (shared with the word lists, so both describe the same word)

ASSETS = os.path.join(bv.ROOT, 'app', 'src', 'main', 'assets')
LANGUAGE = {'bg': 'Bulgarian', 'de': 'German', 'ja': 'Japanese'}
LEXICAL = ('verb', 'noun', 'adj')

# Wiktionary's marks for forms a beginner should not learn (or not first): rare, old, dialectal, colloquial, …, and
# every place name (Austria, Southern-Germany, Western, Macedonian …) except the standard language's own.
UNUSUAL = {'rare', 'archaic', 'obsolete', 'dialectal', 'alternative', 'nonstandard', 'uncommon', 'poetic', 'dated',
           'colloquial', 'literary', 'regional', 'proscribed', 'misspelling', 'slang', 'humorous', 'nonce-word',
           'error-unknown-tag', 'error-unrecognized-form', 'sometimes', 'often', 'also', 'possibly', 'mainly',
           'usually', 'especially', 'pronunciation-spelling', 'eye-dialect', 'informal', 'familiar', 'vulgar',
           'derogatory', 'offensive', 'euphemistic', 'figuratively', 'jargon', 'hypercorrect', 'vernacular',
           'bureaucratese', 'historical', 'traditional', 'deliberate', 'pejorative', 'endearing', 'childish',
           'emphatic', 'short-form', 'variant', 'contraction', 'abbreviation', 'clipping', 'initialism', 'acronym',
           'extended', 'southern-Germany'}
STANDARD_PLACES = {'Germany', 'Standard'}
NONE = ('-', '—', '–', 'none', '')


def unusual(tags, fo=None):
    """True for a form Wiktionary qualifies ("(rare)", "(as an auxiliary)", regional, …)."""
    return (bool(set(tags) & UNUSUAL) or any(t[:1].isupper() and t not in STANDARD_PLACES for t in tags)
            or bool(fo and fo.get('raw_tags')))


# ---------------------------------------------------------------------------------------------- cards

def read_cards(code):
    """Every card of the two word lists: dict(key, list, lemma, reading, meaning, note, kanji, level, line)."""
    cards = []
    for line in open(os.path.join(ASSETS, f'vocab_{code}.tsv'), encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        f = line.rstrip('\n').split('\t') + [''] * 9
        # For the frequency-built lists the speech text is the dictionary word (Hund for "der Hund").
        cards.append(dict(key=f[2], list='vocab', lemma=f[7] or f[2], reading=f[3], meaning=f[4], note=f[6],
                          kanji=f[5], level=int(f[0]), topic=f[1], line=len(cards)))
    for line in open(os.path.join(ASSETS, f'words_{code}.tsv'), encoding='utf-8'):
        if line.startswith('#') or not line.strip():
            continue
        f = line.rstrip('\n').split('\t') + [''] * 8
        lemma = f[2]
        m = re.match(r'(der|die|das) (\S+)$', f[2]) if code == 'de' else None
        if m:
            lemma = m.group(2)
        cards.append(dict(key=f[2], list='words', lemma=lemma, reading=f[3], meaning=f[4], note=f[6], kanji=f[5],
                          level=0, topic=f[0], article=m.group(1) if m else '', line=len(cards)))
    return cards


# ---------------------------------------------------------------------------------------------- bg, de entries

def entry_record(code, e, fixes, norm):
    """build_vocab.py's summary of a lemma entry (same filters), or None when it does not keep the entry."""
    senses = e.get('senses', [])
    word = norm(e['word'])
    if fixes.get(word, ('',))[0] == '-':
        return None
    real = [s for s in senses if not s.get('form_of') and s.get('glosses')
            and not bv.form_target(bv.gloss_of(s)) and not bv.NOT_A_WORD.search(bv.gloss_of(s))
            and 'form-of' not in (s.get('tags') or []) and 'alt-of' not in (s.get('tags') or [])]
    if not real or {'vulgar', 'offensive', 'derogatory', 'ethnic', 'slur'} & set(real[0].get('tags') or []):
        return None
    gloss = bv.clean_gloss(bv.gloss_of(bv.best_sense(real)))
    if not gloss:
        return None
    gender, plural_only = bv.gender_of(e) if e['pos'] == 'noun' else (None, False)
    glosses = ' '.join(g for s in real for g in (s.get('glosses') or [])).lower()
    return dict(word=word, pos=e['pos'], gloss=gloss, grammar=bv.is_grammar(gloss), senses=len(real),
                gender=gender, plural_only=plural_only, glosses=glosses, sense_list=real, entry=e)


def read_entries(code, kaikki_path, wanted):
    """{word: build_vocab's records for it, one per part of speech, in file order} for the words in [wanted],
    {word: the nouns it is the plural of} (Essentials cards such as обувки "shoes"), and {word: records of the
    verb, noun and adjective entries build_vocab passes over} (Lehrer: its one sense is "agent noun of lehren:
    teacher"), for the hand-made Essentials only."""
    fixes = bv.load_fixes(code)
    norm = bv.unstressed if code == 'bg' else (lambda w: w)
    entries, plural_of = collections.defaultdict(list), collections.defaultdict(set)
    loose = collections.defaultdict(list)
    with open(kaikki_path, encoding='utf-8') as f:
        for line in f:
            e = json.loads(line)
            word, pos = e.get('word'), e.get('pos')
            if not word or pos in bv.SKIP_POS or ' ' in word.strip() and pos not in ('phrase', 'intj'):
                continue
            word = norm(word)
            if word not in wanted:
                continue
            for s in e.get('senses', []):
                if pos == 'noun' and 'plural' in (s.get('tags') or []):
                    plural_of[word] |= {norm(fo['word']) for fo in s.get('form_of') or [] if fo.get('word')}
            r = entry_record(code, e, fixes, norm)
            if r and not any(x['pos'] == pos for x in entries[word]):
                entries[word].append(r)
            elif not r and pos in LEXICAL and not any(x['pos'] == pos for x in loose[word]):
                gender, plural_only = bv.gender_of(e) if pos == 'noun' else (None, False)
                glosses = ' '.join(g for s in e.get('senses', []) for g in (s.get('glosses') or [])).lower()
                loose[word].append(dict(word=word, pos=pos, gloss='', grammar=False, senses=0, gender=gender,
                                        plural_only=plural_only, glosses=glosses, sense_list=e.get('senses', []),
                                        entry=e))
    return entries, plural_of, loose


def chosen_entry(code, word, records, fixes):
    """The record build_vocab.py shows for [word] (its part-of-speech order and hand-checked pins)."""
    rank_of = {p: i for i, p in enumerate(bv.POS_PRIORITY)}

    def entry_key(r):
        if r['pos'] in ('noun', 'adj', 'intj', 'phrase'):
            return r['grammar'], 1, -r['senses'], rank_of.get(r['pos'], 99)
        return r['grammar'], 0, rank_of.get(r['pos'], 99), 0
    fix_pos = fixes.get(word, ('', '', ''))[1]
    if fix_pos:
        match = [r for r in records if r['pos'] == fix_pos]
        # build_vocab shows the best entry as that part of speech when there is none: no table for that.
        return min(match, key=entry_key) if match else None
    return min(records, key=entry_key)


def meaning_words(meaning):
    """'good; fine' -> 'good'; '(white) cheese' -> 'cheese': the words that must appear in the entry's glosses."""
    m = re.sub(r'\([^)]*\)', '', meaning.split(';')[0]).strip().lower()
    return re.sub(r'^(to|a|an|the) ', '', m)


def card_entry(code, card, entries, fixes, loose):
    """(record, None) for the entry the card shows, or (None, reason)."""
    w = card['lemma']
    records = entries.get(w, [])
    if card['list'] == 'vocab':
        if not records:
            return None, 'no entry'
        r = chosen_entry(code, w, records, fixes)
        if r is None:
            return None, 'pinned part of speech has no entry'
        shown = fixes.get(w, ('',))[0] or r['gloss']
        if shown != card['meaning']:
            return None, f'entry differs from the card ({shown!r} vs {card["meaning"]!r})'
        return r, None
    # Essentials: no stored part of speech. build_vocab's choice, unless only another entry has the card's meaning
    # ("gut" good: the adjective, not the adverb "well"; "син" blue: the adjective, not the noun "son").
    if card.get('article'):
        records = [r for r in records if r['pos'] == 'noun']
    want = meaning_words(card['meaning'])

    def means(r):
        return want and re.search(r'(^|\W)' + re.escape(want) + r'($|\W)', r['glosses'])
    if not records:
        # An entry build_vocab passes over, only when it says what the card means (der Lehrer "teacher").
        records = [r for r in loose.get(w, []) if means(r) and (r['pos'] == 'noun' or not card.get('article'))]
        if not records:
            return None, 'no entry'
        return records[0], None
    has = [r for r in records if means(r)]
    best = chosen_entry(code, w, records, fixes) or records[0]
    if has and best not in has:
        best = chosen_entry(code, w, has, {}) or has[0]
    return best, None


def card_sense(rec, card, fixes):
    """The sense of the entry the card shows: the one build_vocab took its meaning from, else the one that has the
    card's meaning in it; None when that is unclear (a hand-written meaning)."""
    senses = rec.get('sense_list') or []
    for sense in senses:
        if bv.clean_gloss(bv.gloss_of(sense)) == card['meaning']:
            return sense
    if card['list'] == 'vocab' and not fixes.get(rec['word'], ('',))[0] and senses:
        return bv.best_sense(senses)
    want = meaning_words(card['meaning'])
    return next((s for s in senses if want and want in ' '.join(s.get('glosses') or []).lower()), None)


def reflexive(rec, sense):
    """True when the card's verb goes only with a reflexive pronoun (sich beeilen, sich setzen "to sit down",
    es lohnt sich; радвам се): its sense, or every sense, is reflexive and not also transitive or intransitive
    (waschen, treffen and streiten are used both ways)."""
    def only_reflexive(s):
        tags = set(s.get('tags') or [])
        return 'reflexive' in tags and not tags & {'transitive', 'intransitive', 'ditransitive'}
    senses = rec.get('sense_list') or []
    return bool(sense and only_reflexive(sense)) or bool(senses) and all(only_reflexive(s) for s in senses)


# ---------------------------------------------------------------------------------------------- table helpers

def table(e, source, first_only=False):
    """The entry's inflection-table forms, in order: (form, tags, raw form dict). Tables in the pre-1945 spelling
    or marked archaic are left out; [first_only] keeps only the first of the others (a Bulgarian noun may add one
    for a second stress, дете́ / де́те, whose plurals are dialectal)."""
    out, kept, skip, header = [], 0, False, ''
    for fo in e.get('forms', []):
        if fo.get('source') != source:
            continue
        tags = set(fo.get('tags') or [])
        if 'table-tags' in tags:
            header = fo.get('form', '')
            continue
        if 'inflection-template' in tags:
            skip = fo.get('form', '').endswith('-pre1945') or 'archaic' in header.split()
            kept += not skip
            continue
        if skip or 'class' in tags or (first_only and kept > 1):
            continue
        out.append((fo.get('form', '').strip(), tags, fo))
    return out


def slot(forms, need, avoid=()):
    """The forms of one table cell: the first run of forms tagged [need] (and none of [avoid]), so a second table
    (Bulgarian "ида си" after "ида") or a later block (German subordinate-clause forms) is not mixed in. Unusual
    forms are dropped; [] when the cell is empty ("-")."""
    need, avoid = set(need), set(avoid)
    run, started = [], False
    for form, tags, fo in forms:
        if need <= tags and not tags & avoid:
            started = True
            run.append((form, tags, fo))
        elif started:
            break
    if run and run[0][0] in NONE:
        return []
    return [(form, fo) for form, tags, fo in run if form not in NONE and not unusual(tags, fo)]


def head_forms(e, need):
    """Forms of the headword line ("comparative besser"), without qualified ones."""
    return [fo['form'] for fo in e.get('forms', []) if not fo.get('source') and set(need) <= set(fo.get('tags') or [])
            and not unusual(fo.get('tags') or [], fo)]


# ---------------------------------------------------------------------------------------------- German

DE_PERSONS = [('ich', 'first-person', 'singular'), ('du', 'second-person', 'singular'),
              ('er/sie/es', 'third-person', 'singular'), ('wir', 'first-person', 'plural'),
              ('ihr', 'second-person', 'plural'), ('sie/Sie', 'third-person', 'plural')]
DE_ARTICLE = {'masculine': ('der', 'des'), 'neuter': ('das', 'des'), 'feminine': ('die', 'der')}
CLAUSE = ('subordinate-clause', 'multiword-construction')


# Verbs of position take haben in the standard language (sein in the south) when Wiktionary gives both.
POSITION_VERB = re.compile(r'^(an|vor|fest|herum|rum|da|bei|aus|zu|still|gegenüber|drin|)'
                           r'(liegen|sitzen|stehen|hängen|hocken)$')


def de_verb(e, sense):
    """[sense]: the card's sense (or None): its transitivity picks the auxiliary when Wiktionary allows both."""
    forms = table(e, 'conjugation')
    if not forms:
        return None, 'no conjugation table'
    word = e['word']
    rows = []
    for label, person, number in DE_PERSONS:
        cell = slot(forms, ('indicative', 'present', person, number), CLAUSE)
        if not cell:
            return None, f'no present form for {label}'
        rows.append(('Present', label, de_pick([f for f, _ in cell], word)))
    past1 = slot(forms, ('indicative', 'preterite', 'first-person', 'singular'), CLAUSE)
    past3 = slot(forms, ('indicative', 'preterite', 'third-person', 'singular'), CLAUSE)
    if not past1 or not past3:
        return None, 'no past form'
    if past1[0][0] == past3[0][0]:
        rows.append(('Past', 'ich, er/sie/es', past1[0][0]))
    else:
        rows += [('Past', 'ich', past1[0][0]), ('Past', 'er/sie/es', past3[0][0])]
    # Perfect: the participle a learner uses ("hat gekonnt", not the auxiliary-verb "hat können"; "hat gebacken",
    # not also "hat gebackt"), with the auxiliaries the headword gives without a qualifier (spazieren: "sein or
    # (rare) haben"). Where both are standard the card's sense decides: transitive haben (bekommen "to receive"),
    # intransitive sein (aufstehen, passieren "to happen"), but haben for liegen, sitzen, stehen; with no sense to
    # go by, both (fahren: hat / ist gefahren).
    main = head_forms(e, ('participle', 'past'))
    auxes = {'haben': 'hat', 'sein': 'ist'}
    allowed = {auxes[a] for a in head_forms(e, ('auxiliary',)) if a in auxes}
    tags = set((sense or {}).get('tags') or [])
    by_sense = allowed
    if len(allowed) == 2 and tags & {'transitive', 'reflexive'}:
        by_sense = {'hat'}
    elif len(allowed) == 2 and 'intransitive' in tags:
        by_sense = {'hat'} if POSITION_VERB.match(word) else {'ist'}
    cell = [f for f, _ in slot(forms, ('indicative', 'perfect', 'third-person', 'singular'), ('subordinate-clause',))
            if not main or f.split()[-1] == main[0]]
    perfect = {}
    for wanted in (by_sense, allowed):  # wirbeln: "haben or sein" on the headword, only hat in the table
        for f in cell:
            if not wanted or f.split()[0] in wanted:
                perfect.setdefault(f.split()[0], f)
        if perfect:
            break
    if not perfect:
        return None, 'no perfect form'
    rows += [('Perfect', 'er/sie/es', f) for f in perfect.values()]
    du = [f for f, _ in slot(forms, ('imperative', 'second-person', 'singular'), ('subordinate-clause',))]
    ihr = [f for f, _ in slot(forms, ('imperative', 'second-person', 'plural'), ('subordinate-clause',))]
    if du and ihr:  # modal verbs have none
        rows += [('Imperative', 'du', de_du_imperative(du, ihr[0], word)), ('Imperative', 'ihr', ihr[0])]
    return rows, None


def de_pick(forms, word):
    """The first form, but the full -ere one for verbs in -ern: ich ändere, not the contracted ändre."""
    if word.endswith('ern'):
        full = [f for f in forms if f.split()[0].endswith('ere')]
        if full:
            return full[0]
    return forms[0]


def de_du_imperative(forms, ihr, word):
    """The du-imperative a learner uses: the plain form (komm, geh, mach, sieh, nimm), with -e only where it is
    needed (arbeite, finde, entschuldige, atme, öffne, sammle, ändere). Wiktionary lists the colloquial arbeit and
    entschuldig too, and the contracted ändre first."""
    with_e = [f for f in forms if f.split()[0].endswith('e')]
    plain = [f for f in forms if not f.split()[0].endswith('e')]
    stem = re.sub(r'e?n$', '', ihr.split()[0][:-1] if ihr.split()[0].endswith('t') else '')  # ihr arbeitet -> arbeit
    stem = (plain[0].split()[0] if plain else stem)
    # -e after d/t, after -ig (not zeig), after a consonant + m/n other than l, r, m, n or a vowel's h (atme,
    # rechne; but komm, lern, wohn), and for -eln/-ern verbs.
    needs_e = (re.search(r'([dt]|(?<![aeiouäöü])ig|([^aeiouäöülrhmn]|[^aeiouäöü]h)[mn])$', stem)
               or word.endswith(('eln', 'ern')))
    if with_e and (needs_e or not plain):
        return de_pick(with_e, word)
    return plain[0] if plain else forms[0]


def de_noun(rec, card):
    e = rec['entry']
    head = ' '.join(h.get('expansion', '') for h in e.get('head_templates', []))
    if '(adjectival' in head:
        # der Deutsche, des Deutschen, die Deutschen: Wiktionary's headword line has them with the article.
        sg = [f for f in head_forms(e, ('definite', 'nominative')) if ' ' in f]
        gen = [f for f in head_forms(e, ('definite', 'genitive')) if ' ' in f]
        pl = [f for f in head_forms(e, ('definite', 'plural')) if ' ' in f]
        if not gen and sg and sg[0].split()[0] in ('der', 'das') and '(des)' in head:
            # "Angestellter m (adjectival, definite nominative der Angestellte, genitive (des) Angestellten, …)"
            gen = ['des ' + f for f in head_forms(e, ('genitive',)) if ' ' not in f]
        if not (sg and gen and pl):
            return None, 'adjectival noun without its definite forms'
        if card['list'] != 'plural' and card['key'].split()[0] != sg[0].split()[0]:
            return None, f'card article differs from the entry ({card["key"]!r} vs {sg[0]!r})'
        # The card may read "der Angestellter" (build_vocab adds der to the headword); the table has der Angestellte.
        return [('Noun', 'singular', sg[0]), ('Noun', 'genitive', gen[0]), ('Noun', 'plural', pl[0])], None
    # The card's article must be Wiktionary's main gender, or another one the same headword gives without a
    # qualifier: "Virus n or m" allows der Virus; "Taxi n or (Switzerland, but rare) m" only das Taxi.
    genders = head_genders(e)
    names = {'m': 'masculine', 'f': 'feminine', 'n': 'neuter', 'pl': 'plural'}
    if genders:
        allowed = [names[g] for i, (g, t, q) in enumerate(genders) if i == 0 or t == genders[0][1] and not q]
    else:
        allowed = ['plural' if rec['plural_only'] else rec['gender']]
    article = {'der': 'masculine', 'das': 'neuter'}
    if card['list'] == 'plural':
        gender = allowed[0]
    else:
        first = card['key'].split()[0]
        gender = article.get(first) or (('feminine' if 'feminine' in allowed else 'plural') if first == 'die' else None)
        if gender not in allowed or card['key'] != first + ' ' + rec['word']:
            return None, f'card article is not one Wiktionary gives ({card["key"]!r}: {"/".join(map(str, allowed))})'
    if gender not in DE_ARTICLE and gender != 'plural':
        return None, 'no gender'
    forms = table(e, 'declension', first_only=True)
    if forms:
        sg = [f for f, _ in slot(forms, ('nominative', 'singular'))]
        gen = [f for f, _ in slot(forms, ('genitive', 'singular'))]
        pl = [f for f, _ in slot(forms, ('nominative', 'plural'))]
        gen_pl = [f for f, _ in slot(forms, ('genitive', 'plural'))]
    elif len(e.get('head_templates', [])) == 1 and gender != 'plural':
        # No table, only the headword line: "Tatort m (strong, genitive Tatortes or Tatorts, plural Tatorte)".
        sg, gen, pl, gen_pl = [rec['word']], head_forms(e, ('genitive',)), head_forms(e, ('plural',)), []
        if not pl and 'no plural' not in e['head_templates'][0].get('expansion', ''):
            return None, 'headword line without plural'
    else:
        return None, 'no declension table'
    if gender == 'plural':
        if not pl or not gen_pl or pl[0] != rec['word']:
            return None, 'unclear plural-only noun'
        return [('Noun', 'plural', 'die ' + pl[0]), ('Noun', 'genitive', 'der ' + gen_pl[0])], None
    if not sg or sg[0] != rec['word'] or not gen:
        return None, 'unclear singular'
    genitive = de_genitive(sg[0], gender, gen)
    if not genitive:
        return None, 'unclear genitive'
    art, gen_art = DE_ARTICLE[gender]
    rows = [('Noun', 'singular', f'{art} {sg[0]}'), ('Noun', 'genitive', f'{gen_art} {genitive}')]
    if pl:
        rows.append(('Noun', 'plural', 'die ' + pl[0]))
    return rows, None


def de_genitive(word, gender, forms):
    """The genitive to show: a feminine noun's is the word itself (der Mami, not the article-less Mamis); a
    masculine or neuter one takes -s rather than nothing (des Egos), and of -es / -s the -s after more than one
    syllable (des Systems, des Monats) but Wiktionary's first choice after one (des Hundes, des Hauses)."""
    if gender == 'feminine':
        return word if word in forms else None
    with_s = [f for f in forms if f.endswith('s')] or forms
    if len(re.findall(r'[aeiouyäöü]+', word.lower())) > 1:
        short = [f for f in with_s if f == word + 's']
        if short:
            return short[0]
    return with_s[0] if with_s else None


def head_genders(e):
    """Genders on a German headword line, main one first, as (gender, headword line, qualified):
    "Taxi n or (Switzerland, but rare) m (strong, …)" -> [('n', 0, False), ('m', 0, True)]."""
    out = []
    for i, h in enumerate(e.get('head_templates', [])):
        exp = h.get('expansion', '')
        prefix = re.split(r'\((?:strong|weak|mixed|adjectival|genitive|plural|no plural|uncountable|proper|'
                          r'diminutive|feminine|masculine|indeclinable)', exp)[0]
        if prefix.startswith(e['word']):
            prefix = prefix[len(e['word']):]
        for m in re.finditer(r'(?<![\w-])(m|f|n|pl)(?![\w-])', prefix):
            qualified = bool(re.search(r'\)\s*(or\s*)?$', prefix[:m.start()]))
            if not re.search(r'\([^)]*$', prefix[:m.start()]):  # not inside "(Switzerland, but rare)"
                out.append((m.group(1), i, qualified))
    return out


def de_comparison(e):
    heads = e.get('head_templates', [])
    if heads and '(indeclinable)' in heads[0].get('expansion', ''):
        return None, 'indeclinable'  # rosa, lila: the inflected rosaner is not the main use
    comp, sup = head_forms(e, ('comparative',)), head_forms(e, ('superlative',))
    if not comp or not sup:
        return None, 'not comparable'
    if not sup[0].startswith('am '):
        return None, f'unexpected superlative {sup[0]!r}'
    if e['word'].endswith('ere'):
        return None, 'no base form'  # besondere, obere: "besonderer" is an inflected form, not a comparative
    return [('Comparison', 'comparative', comp[0]), ('Comparison', 'superlative', sup[0])], None


def de_rows(rec, card, sense):
    if rec['pos'] == 'verb':
        if reflexive(rec, sense):
            return None, 'reflexive verb (the table has no sich)'
        return de_verb(rec['entry'], sense)
    if rec['pos'] == 'noun':
        return de_noun(rec, card)
    if rec['pos'] == 'adj':
        return de_comparison(rec['entry'])
    return None, None


# ---------------------------------------------------------------------------------------------- Bulgarian

BG_PERSONS = [('аз', 'first-person', 'singular'), ('ти', 'second-person', 'singular'),
              ('той/тя/то', 'third-person', 'singular'), ('ние', 'first-person', 'plural'),
              ('вие', 'second-person', 'plural'), ('те', 'third-person', 'plural')]
BG_LATIN = dict(zip('абвгдежзийклмнопрстуфхцчшщъьюяѝ',
                    ['a', 'b', 'v', 'g', 'd', 'e', 'ž', 'z', 'i', 'j', 'k', 'l', 'm', 'n', 'o', 'p', 'r', 's', 't',
                     'u', 'f', 'h', 'c', 'č', 'š', 'št', 'ă', 'ʹ', 'ju', 'ja', 'ì']))


def bg_translit(stressed):
    """Wiktionary's Bulgarian transliteration (стре́с -> strés), for the few forms that come without one."""
    out = []
    stressed = re.sub('ь(?=[оО])', 'й', stressed)  # синьо -> sinjo
    for ch in unicodedata.normalize('NFC', stressed):  # й stays one letter; stress marks stay combining
        low = ch.lower()
        lat = BG_LATIN.get(low, ch)
        out.append(lat.capitalize() if ch != low else lat)
    return unicodedata.normalize('NFC', ''.join(out))


def bg_plain(form):
    """The form as the app writes Bulgarian: without stress marks (build_vocab.unstressed), also when the stress
    is a precomposed ѐ (мерцедѐс)."""
    return bv.unstressed(form).replace('ѐ', 'е').replace('Ѐ', 'Е')


def bg_cell(forms, need, avoid=(), limit=2):
    """[(form without stress, reading)] of a table cell; stress variants (и́сках, иска́х) count once."""
    out = {}
    for form, fo in slot(forms, need, avoid):
        plain = bg_plain(form)
        if plain not in out and len(out) < limit:
            out[plain] = unicodedata.normalize('NFC', fo.get('roman') or bg_translit(form))
    return list(out.items())


# Its aorist бих is today the conditional auxiliary ("would"); the past of "to be" a learner needs is съм's бях.
BG_NO_PAST = {'бъда'}


def bg_verb(e):
    forms = table(e, 'conjugation')
    if not forms:
        return None, 'no conjugation table'
    # The headword's aspect ("impf or pf" for използвам and съм); the table's only when the headword has none: where
    # the two differ the table is the one that is wrong (it calls perfective изпитам and успея imperfective).
    first_tags = next((fo['form'] for fo in e.get('forms', []) if fo.get('source') == 'conjugation'
                       and 'table-tags' in (fo.get('tags') or [])), '').split()
    head_tags = {t for fo in e.get('forms', []) if 'canonical' in (fo.get('tags') or []) for t in fo['tags']}
    aspects = [a for a in ('imperfective', 'perfective') if a in head_tags]
    table_aspects = [a for a in ('imperfective', 'perfective') if a in first_tags]
    if not aspects or len(aspects) == 2 and len(table_aspects) == 1:
        aspects = table_aspects  # съм, нямам: "impf or pf" on the headword, imperfective in the table
    if not aspects:
        return None, 'no aspect'
    rows = [('Verb', 'aspect', ' and '.join(aspects), '')]
    for section, tense in (('Present', 'present'), ('Past', 'aorist')):
        cells = []
        for label, person, number in BG_PERSONS:
            cell = bg_cell(forms, ('indicative', tense, person, number),
                           ('future', 'negative', 'past-future', 'participle', 'imperfect', 'perfect', 'conditional'))
            cells.append((label, cell))
        if not any(cell for _, cell in cells) or tense == 'aorist' and bg_plain(e['word']) in BG_NO_PAST:
            if tense == 'present':
                return None, 'no present forms'
            continue  # imperfective ида has no aorist
        if not all(cell for _, cell in cells):
            return None, f'{section.lower()} incomplete'
        rows += [(section, label, form, reading) for label, cell in cells for form, reading in cell]
    return rows, None


def bg_noun(rec):
    forms = table(rec['entry'], 'declension', first_only=True)
    if not forms:
        return None, 'no declension table'
    # One form a cell: a second plural Wiktionary gives untagged is often an old one (човеци, пци, телци).
    avoid = ('vocative', 'count-form')
    sg = bg_cell(forms, ('indefinite', 'singular'), avoid, limit=1)
    full = bg_cell(forms, ('definite', 'singular', 'subjective'), avoid, limit=1)
    short = bg_cell(forms, ('definite', 'singular', 'objective'), avoid, limit=1)
    definite = bg_cell(forms, ('definite', 'singular'), avoid, limit=1)
    pl = bg_cell(forms, ('indefinite', 'plural'), avoid, limit=1)
    pl_def = bg_cell(forms, ('definite', 'plural'), avoid, limit=1)
    count = bg_cell(forms, ('count-form', 'plural'), ('vocative',), limit=1)
    if (sg and definite and definite[0][0] == sg[0][0]) or (pl and pl_def and pl_def[0][0] == pl[0][0]):
        return None, 'definite form same as indefinite'  # a broken table: every cell is the word (реформа)
    if sg and not gender_fits(rec, sg[0][0], full and short, definite[0][0] if definite else ''):
        return None, f'gender {rec["gender"]} does not fit the definite form'
    rows = []
    if rec['gender']:
        rows.append(('Noun', 'gender', rec['gender'], ''))
    if not sg:  # plural only (пари "money")
        if not pl or not pl_def or bg_plain(rec['entry']['word']) != pl[0][0]:
            return None, 'unclear plural-only noun'
        rows += [('Noun', 'plural', f, r) for f, r in pl] + [('Noun', 'plural definite', f, r) for f, r in pl_def]
        return rows, None
    if sg[0][0] != rec['word']:
        return None, f'table singular {sg[0][0]!r} is not the word'
    rows += [('Noun', 'singular', f, r) for f, r in sg]
    if full and short:
        rows += [('Noun', 'definite (full article)', f, r) for f, r in full]
        rows += [('Noun', 'definite (short article)', f, r) for f, r in short]
    elif definite:
        rows += [('Noun', 'definite', f, r) for f, r in definite]
    else:
        return None, 'no definite form'
    if pl:
        if not pl_def:
            return None, 'plural without definite form'
        rows += [('Noun', 'plural', f, r) for f, r in pl] + [('Noun', 'plural definite', f, r) for f, r in pl_def]
    # Count form (два града): masculine things only. Nouns for people take the plural after numbers (двама
    # служители); those have a feminine counterpart on their headword, or end in -тел. A count form that is the
    # plural, or keeps the ъ its other forms drop (организъма), is Wiktionary's slip.
    head_args = {k: v for h in rec['entry'].get('head_templates', []) for k, v in (h.get('args') or {}).items()}
    person = 'f' in head_args or rec['word'].endswith('тел')
    if count and rec['gender'] == 'masculine' and not person and (not pl or count[0][0] != pl[0][0]) and not (
            short and count[0][0].count('ъ') > short[0][0].count('ъ')
            and count[0][0].replace('ъ', '') == short[0][0].replace('ъ', '')):
        rows += [('Noun', 'count form', f, r) for f, r in count]
    return rows, None


def gender_fits(rec, singular, articles, definite):
    """The gender row must agree with the table: masculine has a full and short article (градът, града) or,
    ending in -а/-я/-о, takes -та/-то (бащата, дядото); feminine -та (дланта); neuter -то (детето)."""
    gender = rec['gender']
    if not gender:
        return True
    if gender == 'masculine':
        return bool(articles) or (singular[-1:] in 'ая' and definite.endswith('та')) or (
            singular[-1:] in 'оеиую' and definite.endswith('то'))
    if articles:
        return False
    return definite.endswith({'feminine': 'та', 'neuter': 'то'}[gender])


def bg_adj(e):
    forms = table(e, 'declension', first_only=True)
    avoid = ('comparative', 'superlative', 'definite')
    cells = [(label, bg_cell(forms, need, avoid, limit=1)) for label, need in (
        ('masculine', ('indefinite', 'masculine', 'singular')), ('feminine', ('indefinite', 'feminine', 'singular')),
        ('neuter', ('indefinite', 'neuter', 'singular')), ('plural', ('indefinite', 'plural')))]
    if not all(cell for _, cell in cells):
        return None, 'no declension table' if not forms else 'incomplete declension'
    if cells[0][1][0][0] != bg_plain(e['word']):
        return None, 'table masculine is not the word'
    return [('Adjective', label, cell[0][0], cell[0][1]) for label, cell in cells], None


def bg_rows(rec, card, sense):
    if rec['pos'] == 'verb':
        rows, why = bg_verb(rec['entry'])
        # A verb used only with се/си (радвам се "to be glad") whose table is the plain verb's.
        if rows and (reflexive(rec, sense) or re.search(r'(^|\W)(се|си)(\W|$)', card['meaning'])) and not any(
                re.search(r' (се|си)$', r[2]) for r in rows):
            return None, 'reflexive verb (the table has no се)'
    elif rec['pos'] == 'noun':
        if card['list'] == 'vocab' and (rec['gender'] or '') != card['note']:
            return None, f'gender differs from the card note ({rec["gender"]} vs {card["note"]})'
        rows, why = bg_noun(rec)
    elif rec['pos'] == 'adj':
        rows, why = bg_adj(rec['entry'])
    else:
        return None, None
    return bg_checked(rows, card) if rows else (None, why)


def bg_checked(rows, card):
    """The rows, or (None, reason) when Wiktionary's table cannot be right for the card: it is another word's
    (пожелая with желая's forms), has a Latin form or a stress mark on a consonant, or stresses the word itself
    differently from the card's reading (убе́жище in the table, убежи́ще on the card)."""
    words = [form for section, label, form, reading in rows if label not in ('gender', 'aspect')]
    if not words or re.sub(r' (се|си)$', '', words[0]) != card['lemma'] and card['list'] != 'plural':
        return None, f'table is for another word ({words[0] if words else ""})'
    for section, label, form, reading in rows:
        if label in ('gender', 'aspect'):
            continue
        if not re.match(r'^[а-яѝ]+(?:[ -][а-яѝ]+)*$', form.lower()) or re.search(
                r'[^aeiouAEIOU\u0306][\u0300\u0301]', unicodedata.normalize('NFD', reading)):
            return None, f'malformed form {form!r} ({reading})'
    stress = re.compile('[\u0300\u0301]')
    mine = unicodedata.normalize('NFD', rows[1 if rows[0][1] in ('gender', 'aspect') else 0][3].split()[0])
    theirs = unicodedata.normalize('NFD', (card['reading'].split() or [''])[0]) if card['list'] == 'vocab' else ''
    if stress.search(mine) and stress.search(theirs) and len(re.findall('[aeiouă]', theirs)) > 1 and mine != theirs:
        return None, f'stress differs from the card ({mine} vs {theirs})'
    return rows, None


# ---------------------------------------------------------------------------------------------- Japanese

GODAN = {  # dictionary ending: a-row (ない), i-row (ます), e-row (potential), て, た
    'う': ('わ', 'い', 'え', 'って', 'った'), 'く': ('か', 'き', 'け', 'いて', 'いた'),
    'ぐ': ('が', 'ぎ', 'げ', 'いで', 'いだ'), 'す': ('さ', 'し', 'せ', 'して', 'した'),
    'つ': ('た', 'ち', 'て', 'って', 'った'), 'ぬ': ('な', 'に', 'ね', 'んで', 'んだ'),
    'ぶ': ('ば', 'び', 'べ', 'んで', 'んだ'), 'む': ('ま', 'み', 'め', 'んで', 'んだ'),
    'る': ('ら', 'り', 'れ', 'って', 'った'),
}
KANA = re.compile(r'^[ぁ-ゟ゠-ヿ]+$')


def ja_class(pos_raw):
    """The conjugation class from JMdict's first part-of-speech description, or None (no table)."""
    d = (pos_raw[0] if pos_raw else '').lower()
    if d == 'ichidan verb':
        return 'ichidan'
    m = re.match(r"godan verb with '(\w+)' ending$", d)
    if m:
        return 'godan'
    return {"godan verb with 'ru' ending (irregular verb)": 'aru', 'godan verb - iku/yuku special class': 'iku',
            'godan verb - -aru special class': 'aru-special', 'kuru verb - special class': 'kuru',
            'suru verb - included': 'suru', 'suru verb - special class': 'suru-s',
            'ichidan verb - zuru verb (alternative form of -jiru verbs)': 'zuru',
            'adjective (keiyoushi)': 'i', 'adjective (keiyoushi) - yoi/ii class': 'ii',
            'adjectival nouns or quasi-adjectives (keiyodoshi)': 'na'}.get(d)


def ja_verb_forms(kana, cls):
    """{slot: kana} for a verb, or None. Slots: masu, nai, ta, te, potential."""
    if cls == 'kuru':
        if not kana.endswith('くる'):
            return None
        s = kana[:-2]
        return dict(masu=s + 'きます', nai=s + 'こない', ta=s + 'きた', te=s + 'きて', potential=s + 'こられる')
    if cls in ('suru', 'suru-s'):
        if not kana.endswith('する'):
            return None
        s = kana[:-2]
        return dict(masu=s + 'します', nai=s + 'しない', ta=s + 'した', te=s + 'して',
                    potential='できる' if not s else None)
    if cls in ('ichidan', 'zuru'):
        if cls == 'zuru':
            if not kana.endswith('ずる'):
                return None
            kana = kana[:-2] + 'じる'  # 感ずる conjugates like 感じる
        if not kana.endswith('る'):
            return None
        s = kana[:-1]
        return dict(masu=s + 'ます', nai=s + 'ない', ta=s + 'た', te=s + 'て', potential=s + 'られる')
    end = kana[-1:]
    if end not in GODAN:
        return None
    a, i, e, te, ta = GODAN[end]
    s = kana[:-1]
    if cls == 'iku':
        if end != 'く':
            return None
        te, ta = 'って', 'った'
    if cls == 'aru-special':  # くださる: ください, くださいます
        if end != 'る':
            return None
        i = 'い'
    nai = 'ない' if cls == 'aru' and kana.endswith('ある') else s + a + 'ない'
    return dict(masu=s + i + 'ます', nai=nai, ta=s + ta, te=s + te, potential=None if cls == 'aru' else s + e + 'る')


def ja_romaji(parts, verb=False):
    """Hepburn romaji of a form given as its words: ['たべません', 'でした'] -> 'tabemasen deshita'."""
    return ' '.join(bv.kana_to_romaji(p, verb and i == len(parts) - 1) for i, p in enumerate(parts))


def ja_readings(e):
    """The kana readings a Wiktionary entry is for."""
    out = set()
    if KANA.match(e['word']):
        out.add(e['word'])
    for h in e.get('head_templates', []):
        for k, v in (h.get('args') or {}).items():
            v = re.sub(r'[.^%-]', '', str(v))
            if k.isdigit() and v and KANA.match(v):
                out.add(v)
    for fo in e.get('forms', []):
        if 'canonical' in (fo.get('tags') or []) and fo.get('ruby'):
            # 食べる with ruby [食, た] -> たべる
            text, reading = fo['form'], ''
            for base, ruby in fo['ruby']:
                pos = text.find(base)
                if pos < 0:
                    break
                reading += text[:pos] + ruby
                text = text[pos + len(base):]
            else:
                if KANA.match(reading + text):
                    out.add(reading + text)
    return out


def ja_confirmed(e, kana):
    """{form in kana: its tag sets} that Wiktionary's modern conjugation tables give for the entry read [kana]
    (kana forms as they are, kanji forms with the kanji part replaced by its reading), and the romaji forms."""
    word = e['word']
    # The kanji part of the headword and its reading: 食べる/たべる -> 食/た (the okurigana べる is shared).
    suffix = 0
    while suffix < min(len(word), len(kana)) and word[-1 - suffix] == kana[-1 - suffix]:
        suffix += 1
    stem_w, stem_k = word[:len(word) - suffix], kana[:len(kana) - suffix]
    out, roman = collections.defaultdict(set), set()
    classical = False
    for fo in e.get('forms', []):
        tags = set(fo.get('tags') or [])
        if 'inflection-template' in tags:
            classical = fo.get('form', '').startswith('ja-conj-bungo')  # 古典 (classical) forms
            continue
        if classical or not fo.get('source') or tags & {'table-tags', 'class'}:
            continue
        form = fo.get('form', '')
        if fo.get('roman'):
            roman.add(fo['roman'])
        if re.match(r'^[a-zāīūēō\' ]+$', form):
            roman.add(form)
        elif KANA.match(form):
            out[form].add(frozenset(tags))
        elif stem_w and form.startswith(stem_w) and KANA.match(form[len(stem_w):] or 'あ') and cls_allows_kanji(e):
            out[stem_k + form[len(stem_w):]].add(frozenset(tags))
    return out, {plain_romaji(r) for r in roman}


def plain_romaji(text):
    return re.sub(r"[\s'-]", '', text.lower())


def cls_allows_kanji(e):
    """来る reads こ/き in its forms: its kanji forms cannot be turned into kana by the dictionary reading."""
    return not any((h.get('args') or {}).get('type') == 'kuru' for h in e.get('head_templates', []))


# Wiktionary's ja-verb "type" for each class, to read its headword line (stem and past) as confirmation.
WIKT_TYPE = {'godan': ('1',), 'iku': ('1', '1s'), 'aru': ('1',), 'aru-special': ('1',), 'ichidan': ('2',),
             'zuru': ('2', 'zuru'), 'kuru': ('kuru',), 'suru': ('suru', 'suru-i-ku', 'suru-indep'),
             'suru-s': ('suru', 'suru-i-ku', 'suru-indep')}
WIKT_INFL = {'i': ('i', 'い', 'is'), 'ii': ('i', 'い', 'is'), 'na': ('na', 'な')}
SAME_INFL = {'i': ('i', 'い'), 'ii': ('is',), 'na': ('na', 'な')}  # Wiktionary's own name for exactly this class


# Wiktionary's tables give a potential for every verb, also where Japanese has none or it means something else
# (できる -> できられる, わかる -> わかれる "to part"). Only transitive verbs get it, and not these.
NO_POTENTIAL = {'くれる', 'しる'}


def ja_rows(card, cls, spellings, entries, transitive):
    """Rows for a Japanese verb or adjective card, or (None, reason). [spellings]: the word's kanji spellings in
    JMdict (Wiktionary may have 見付かる where JMdict lists 見つかる first) and its kana."""
    kana = card['key']
    want_pos = 'verb' if cls not in WIKT_INFL else 'adj'
    found = [e for w in spellings for e in entries.get(w, []) if kana in ja_readings(e)]
    cands = [e for e in found if e['pos'] == want_pos]
    if not cands:
        return None, 'no Wiktionary entry with this reading'
    if cls in WIKT_INFL:
        cands = [e for e in cands if any((h.get('args') or {}).get('infl') in WIKT_INFL[cls]
                                         for h in e.get('head_templates', []))]
        if not cands:
            return None, f'Wiktionary does not have it as a {cls}-adjective'
    # Some verbs' tables sit under a "suffix" entry of the same verb (出す, 疲れる): those confirm forms too.
    pool = cands + [e for e in found if e['pos'] == 'suffix' and want_pos == 'verb']
    confirmed, roman = collections.defaultdict(set), set()
    for e in pool:
        c, r = ja_confirmed(e, kana)
        for k, v in c.items():
            confirmed[k] |= v
        roman |= r

    def ok(form, tag=None):
        if tag:
            return any(tag in t and 'colloquial' not in t for t in confirmed.get(form, ()))
        return form in confirmed or plain_romaji(bv.kana_to_romaji(form)) in roman

    # An adjective entry without a table (確実, 気持ちいい) still names its class, and the class fixes every form;
    # not for one ending in ない, often a verb's negative (すまない, とんでもない: no すまなくない).
    same_class = cls in SAME_INFL and not kana.endswith('ない') and any(
        (h.get('args') or {}).get('infl') in SAME_INFL[cls] for e in cands for h in e.get('head_templates', []))

    if cls in ('i', 'ii'):
        if not kana.endswith('いい' if cls == 'ii' else 'い'):
            return None, 'unexpected adjective ending'
        s = kana[:-2] + 'よ' if cls == 'ii' else kana[:-1]
        forms = [('present', [kana]), ('negative', [s + 'く', 'ない']), ('past', [s + 'かった']),
                 ('past negative', [s + 'く', 'なかった']), ('て-form', [s + 'くて'])]
        missing = [label for label, parts in forms[1:3] + forms[4:] if not ok(''.join(parts))]
        if missing and same_class and not confirmed:
            missing = []
        if missing:
            return None, 'Wiktionary does not confirm ' + ', '.join(missing)
        if kana.endswith('ない'):  # とんでもない, もったいない: their negatives (とんでもなくない) are not used
            forms = [x for x in forms if 'negative' not in x[0]]
        return [('い-adjective', label, ''.join(p), ja_romaji(p)) for label, p in forms], None
    if cls == 'na':
        forms = [('present', [kana, 'だ']), ('negative', [kana, 'じゃ', 'ない']), ('past', [kana, 'だった']),
                 ('past negative', [kana, 'じゃ', 'なかった'])]
        missing = [label for label, parts in forms if not ok(''.join(parts))]
        if missing and same_class and not confirmed:
            missing = []
        if missing:
            return None, 'Wiktionary does not confirm ' + ', '.join(missing)
        return [('な-adjective', label, ''.join(p), ja_romaji(p)) for label, p in forms], None
    f = ja_verb_forms(kana, cls)
    if not f:
        return None, f'unexpected ending for a {cls} verb'
    # Of -する verbs like 愛する, Wiktionary's tables put the godan-like あいさない first for every one (also
    # とくさない, ようさない); しない is the form all of them take, so that is shown.
    missing = [slot for slot in ('masu', 'nai', 'ta', 'te') if not ok(f[slot])]
    if missing and head_confirms(cands, cls, f):
        missing = []  # no table, but the headword line gives the class, the stem and the past (誘う)
    if missing:
        return None, 'Wiktionary does not confirm ' + ', '.join(missing)
    stem = f['masu'][:-2]
    rows = [('Polite', 'present', [f['masu']]), ('Polite', 'negative', [stem + 'ません']),
            ('Polite', 'past', [stem + 'ました']), ('Polite', 'past negative', [stem + 'ません', 'でした']),
            ('Plain', 'dictionary', [kana]), ('Plain', 'negative', [f['nai']]), ('Plain', 'past', [f['ta']]),
            ('Plain', 'past negative', [f['nai'][:-1] + 'かった']), ('て-form', 'て-form', [f['te']])]
    if (f['potential'] and transitive and cls != 'aru-special' and kana not in NO_POTENTIAL
            and ok(f['potential'], 'potential') and not other_verb(f['potential'], card['kanji'], kana)):
        rows.append(('Potential', 'can …', [f['potential']]))
    return [(sec, label, ''.join(p), ja_romaji(p, verb=label == 'dictionary')) for sec, label, p in rows], None


def other_verb(potential, kanji, kana):
    """True when the potential is spelled like another verb (わる -> われる "to break", かう -> かえる "to return"):
    in kana only it would read as that verb. 読める (spelled with the card's own kanji) is the potential itself."""
    stem = kanji[:len(kanji) - len(os.path.commonprefix([kanji[::-1], kana[::-1]]))] if kanji else ''
    return any(not (stem and keb.startswith(stem)) for keb in JM_VERBS.get(potential, ()))


JM_VERBS = {}  # kana -> kanji spellings of the JMdict verbs read so (filled by build_japanese)


def head_confirms(entries, cls, f):
    """True when an entry's headword line ("transitive godan (stem 誘い (sasoi), past 誘った (sasotta))") has the
    same class, masu-stem and past as made for the card: the class fixes the other forms."""
    stem, past = plain_romaji(bv.kana_to_romaji(f['masu'][:-2])), plain_romaji(bv.kana_to_romaji(f['ta']))
    for e in entries:
        if not any((h.get('args') or {}).get('type') in WIKT_TYPE[cls] for h in e.get('head_templates', [])):
            continue
        stems = {plain_romaji(fo.get('roman', '')) for fo in e.get('forms', []) if fo.get('tags') == ['stem']}
        pasts = {plain_romaji(fo.get('roman', '')) for fo in e.get('forms', []) if fo.get('tags') == ['past']}
        if stem in stems and past in pasts:
            return True
    return False


def jmdict_entries(path):
    """build_vocab.py's JMdict pass (same filter and order), keeping every entry's part-of-speech descriptions."""
    out = []
    for _, el in ET.iterparse(gzip.open(path), events=('end',)):
        if el.tag != 'entry':
            continue
        kebs = [(k.findtext('keb'), [p.text for p in k.findall('ke_pri')]) for k in el.findall('k_ele')]
        rebs = [(r.findtext('reb'), [p.text for p in r.findall('re_pri')]) for r in el.findall('r_ele')]
        pri = [p for _, ps in kebs + rebs for p in ps]
        nf = min((int(p[2:]) for p in pri if p.startswith('nf')), default=None)
        everyday = any(p in ('ichi1', 'spec1') for p in pri)
        senses = el.findall('sense')
        pos_raw = [p.text or '' for s in senses[:1] for p in s.findall('pos')]
        gloss = next((g.text for s in senses for g in s.findall('gloss') if g.text), '')
        out.append(dict(nf=nf if nf is not None else 30, listed=nf is not None or everyday, everyday=everyday,
                        bonus=sum(1 for p in pri if p in ('news1', 'ichi1', 'spec1')), kana=rebs[0][0],
                        kanji=kebs[0][0] if kebs else '', gloss=bv.clean_gloss(gloss), pos=bv.jm_pos(pos_raw),
                        pos_raw=pos_raw, kebs=[k for k, _ in kebs], rebs=[r for r, _ in rebs]))
        el.clear()
    out.sort(key=lambda r: (0 if r['everyday'] else 1, r['nf'], -r['bonus']))
    return out


def build_japanese(cards, kaikki_path, jmdict_path):
    jm = jmdict_entries(jmdict_path)
    for r in jm:
        if r['pos'] == 'verb':
            for reading in r['rebs']:
                JM_VERBS.setdefault(reading, set()).update(r['kebs'] or [reading])
    # The level list: build_vocab's rows in order (first entry per kana), matched card by card.
    level_rows, seen = [], set()
    for r in jm:
        if not r['listed'] or r['pos'] in bv.SKIP_POS or not r['gloss'] or r['kana'] in seen:
            continue
        seen.add(r['kana'])
        level_rows.append(r)
    by_reading = collections.defaultdict(list)
    for r in jm:  # most common first
        for reading in r['rebs']:
            by_reading[reading].append(r)
    vocab = [c for c in cards if c['list'] == 'vocab']
    jm_of = {}
    for c, r in zip(vocab, level_rows):
        jm_of[c['line']] = r if (r['kana'], r['kanji']) == (c['key'], c['kanji']) else None
    for c in cards:
        if c['list'] == 'words':  # the Essentials: the most common entry read so with the card's kanji
            jm_of[c['line']] = next((r for r in by_reading.get(c['key'], [])
                                     if not c['kanji'] or c['kanji'] in r['kebs']), None)
    wanted = {w for c in cards if jm_of.get(c['line']) for w in [c['key']] + jm_of[c['line']]['kebs']}
    entries = collections.defaultdict(list)
    with open(kaikki_path, encoding='utf-8') as f:
        for line in f:
            e = json.loads(line)
            if e.get('word') in wanted and e.get('pos') in ('verb', 'adj', 'suffix'):
                entries[e['word']].append(e)
    results = {}
    for c in cards:
        r = jm_of.get(c['line'])
        if r is None:
            results[c['line']] = (None, 'not found in JMdict as listed')
            continue
        if r['pos'] not in ('verb', 'adj'):
            results[c['line']] = ((None, r['pos']), None)  # nouns and small words: nothing to conjugate
            continue
        cls = ja_class(r['pos_raw'])
        if cls is None:
            results[c['line']] = (None, f'no table for "{r["pos_raw"][0] if r["pos_raw"] else "?"}"')
            continue
        rows, why = ja_rows(c, cls, r['kebs'] + [c['key']], entries, 'transitive verb' in r['pos_raw'])
        results[c['line']] = ((rows, ('ja', r['kana'], r['kanji'], cls)), None) if rows else (None, why)
    return results


# ---------------------------------------------------------------------------------------------- driver

def build_european(code, cards, kaikki_path):
    fixes = bv.load_fixes(code)
    wanted = {c['lemma'] for c in cards}
    entries, plural_of, loose = read_entries(code, kaikki_path, wanted)
    # Essentials plurals (обувки, die Schuhe) take the table of their singular.
    lemma_of = {}
    for c in cards:
        if c['list'] == 'words' and not entries.get(c['lemma']) and len(plural_of.get(c['lemma'], ())) == 1:
            lemma_of[c['line']] = next(iter(plural_of[c['lemma']]))
    if lemma_of:
        more, _, _ = read_entries(code, kaikki_path, set(lemma_of.values()))
        entries.update(more)
    make = de_rows if code == 'de' else bg_rows
    results = {}
    for c in cards:
        if ' ' in c['lemma'] or c['lemma'].endswith('?'):
            results[c['line']] = ((None, 'phrase'), None)
            continue
        if c['line'] in lemma_of:
            singular = lemma_of[c['line']]
            nouns = [r for r in entries.get(singular, []) if r['pos'] == 'noun']
            if not nouns:
                results[c['line']] = (None, 'plural of a word without a noun entry')
                continue
            rec = nouns[0]
            plural = 'die ' + c['lemma'] if code == 'de' else c['lemma']
            rows, why = make(rec, dict(c, list='plural'), None)
            if rows and not any(r[1] == 'plural' and r[2] == plural for r in rows):
                rows, why = None, 'the card is not the plural of the singular'
            results[c['line']] = ((rows, id(rec)), None) if rows else (None, why)
            continue
        rec, why = card_entry(code, c, entries, fixes, loose)
        if rec is None:
            results[c['line']] = (None, why)
            continue
        if rec['pos'] not in LEXICAL:
            # Adverbs and small words have no table; a German adverb's comparison is kept to compare with an
            # adjective spelled the same ("gut" good / well: besser, am besten either way).
            alt = de_comparison(rec['entry'])[0] if code == 'de' and rec['pos'] == 'adv' else None
            results[c['line']] = ((alt, 'adv') if alt else (None, rec['pos']), None)
            continue
        rows, why = make(rec, c, card_sense(rec, c, fixes))
        results[c['line']] = ((rows, id(rec)), None) if rows else (None, why)
    return results


def main():
    args = sys.argv[1:]
    skipped_path = None
    if '--skipped' in args:
        i = args.index('--skipped')
        skipped_path = args[i + 1]
        del args[i:i + 2]
    code = args[0]
    if code not in LANGUAGE or len(args) != (3 if code == 'ja' else 2):
        sys.exit(__doc__)
    cards = read_cards(code)
    results = build_japanese(cards, args[1], args[2]) if code == 'ja' else build_european(code, cards, args[1])
    # One table per spelling, so every card with that spelling must show the same word, or forms that are just
    # as true of it: an interjection that is the verb's own form (благодаря "thank you" / "to thank"), a German
    # adverb with the adjective's comparison ("gut" well / good).
    by_key = collections.OrderedDict()
    for c in cards:
        by_key.setdefault(c['key'], []).append(c)
    out_rows, skipped, kinds = [], [], collections.Counter()
    for key, group in by_key.items():
        got = [results[c['line']] for c in group]  # (rows or None, entry id / 'adv' / part of speech), reason
        tables = [p[0] for p, why in got if p and p[0]]
        reasons = [why for p, why in got if not p and why]
        if not tables:
            if reasons:
                skipped.append((key, reasons[0], group[0]))
            continue
        if all(p and p[1] == 'adv' for p, _ in got):
            continue  # only adverbs: no table
        bare = [p[1] for p, _ in got if p and not p[0]]
        if (reasons or any(t != tables[0] for t in tables)
                or any(pos not in ('intj', 'phrase') for pos in bare)
                or bare and not any(row[2] == key for row in tables[0])):
            skipped.append((key, reasons[0] if reasons else 'cards with different words share this spelling',
                            group[0]))
            continue
        for row in tables[0]:
            section, label, form = row[:3]
            reading = row[3] if len(row) > 3 else ''
            out_rows.append((key, section, label, form, reading))
        kinds[tables[0][0][0]] += 1
    path = os.path.join(ASSETS, f'forms_{code}.tsv')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(f'# {LANGUAGE[code]} word forms from English Wiktionary (kaikki.org), CC BY-SA. '
                f'Generated by tools/build_forms.py.\n')
        f.write('# word<TAB>section<TAB>label<TAB>form<TAB>reading\n')
        for row in out_rows:
            f.write('\t'.join(x.replace('\t', ' ').replace('\n', ' ') for x in row) + '\n')
    words = len({r[0] for r in out_rows})
    print(f'{code}: {words} words with forms, {len(out_rows)} rows -> {os.path.relpath(path, bv.ROOT)}')
    print('  first section:', dict(kinds.most_common()))
    why = collections.Counter(re.sub(r"\(.*|'.*", '', s[1]).strip() for s in skipped)
    print(f'  skipped {len(skipped)}:', dict(why.most_common()))
    if skipped_path:
        with open(skipped_path, 'w', encoding='utf-8') as f:
            for key, reason, c in skipped:
                f.write(f'{key}\t{c["list"]}\t{c["level"]}\t{c["meaning"]}\t{reason}\n')


if __name__ == '__main__':
    main()
