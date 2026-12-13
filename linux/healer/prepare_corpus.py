#!/usr/bin/env python3
"""Extract human-authored academic prose from a fixed CC BY OpenStax edition.

No download happens unless --download is passed. The outputs are for next-token
pretraining, without private transcripts or generated training examples.
"""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re
from urllib.request import HTTPRedirectHandler, Request, build_opener
import xml.etree.ElementTree as ET


REVISION = '4c04b87eb2753872c2d442fe9736859ddb27bb72'
REPOSITORY = 'openstax/osbooks-college-success-bundle'
RAW = f'https://raw.githubusercontent.com/{REPOSITORY}/{REVISION}/'
LICENSE = 'https://creativecommons.org/licenses/by/4.0/'
MANIFEST = 'collections/preparing-for-college-success.collection.xml'
MAX_BYTES = 1_000_000
DOCS = {
    'train': ('m00007', 'm00008', 'm00009', 'm00010', 'm00011', 'm00013', 'm00014', 'm00018', 'm00019', 'm00020', 'm00024'),
    'validation': ('m00016',),
    'test': ('m00021',),
}
SKIP = {'cite', 'blockquote', 'quote', 'footnote', 'figure', 'media', 'caption', 'image', 'table', 'iframe', 'exercise', 'example', 'solution'}


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('Unexpected redirect from the pinned publisher repository.')


def read_file(name, local_dir):
    if local_dir is not None:
        with (local_dir / name.replace('/', '_')).open('rb') as file:
            data = file.read(MAX_BYTES + 1)
    else:
        with build_opener(NoRedirects()).open(Request(RAW + name), timeout=15) as file:
            data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError(f'Oversize source: {name}')
    return data


def local_name(tag):
    return tag.rsplit('}', 1)[-1]


def text_fragments(node):
    if local_name(node.tag) in SKIP:
        return
    if node.text:
        yield node.text
    for child in node:
        yield from text_fragments(child)
        if child.tail:
            yield child.tail


def text(node):
    return re.sub(r'\s+', ' ', ''.join(text_fragments(node))).strip()


def extract(document):
    doc = ET.fromstring(document)
    title = text(doc.find('{*}title'))
    content = doc.find('{*}content')
    if not title or content is None:
        raise ValueError('Expected source chapter title and content.')

    def prose(node):
        if local_name(node.tag) in SKIP:
            return
        if local_name(node.tag) == 'para':
            paragraph = text(node)
            if len(paragraph) >= 48 and not paragraph.startswith(('“', '‘', '"', '—')):
                yield paragraph
        else:
            for child in node:
                yield from prose(child)

    body = '\n\n'.join(dict.fromkeys(prose(content)))
    if len(body) < 400:
        raise ValueError(f'Insufficient academic prose in {title}.')
    return title, title + '\n\n' + body


def prepare(local_dir, output):
    license_text = read_file('LICENSE', local_dir).decode('utf-8')
    manifest = read_file(MANIFEST, local_dir)
    collection = ET.fromstring(manifest)
    license_node = collection.find('.//{http://cnx.rice.edu/mdml}license')
    if ('Creative Commons Attribution 4.0 International Public License' not in license_text
            or license_node is None or license_node.get('url', '').replace('http://', 'https://') != LICENSE):
        raise ValueError('Publisher license at the pinned revision is not CC BY 4.0.')
    allowed_modules = {item.get('document') for item in collection.findall('.//{*}module')}

    splits = defaultdict(list)
    sources = []
    for split, ids in DOCS.items():
        for document_id in ids:
            if document_id not in allowed_modules:
                raise ValueError(f'{document_id} is absent from the licensed book manifest.')
            name = f'modules/{document_id}/index.cnxml'
            document = read_file(name, local_dir)
            title, chapter = extract(document)
            splits[split].append(chapter)
            sources.append({'title': title, 'document_id': document_id, 'split': split,
                            'url': RAW + name, 'source_sha256': sha256(document).hexdigest(),
                            'extracted_sha256': sha256(chapter.encode('utf-8')).hexdigest()})

    output.mkdir(parents=True, exist_ok=False)
    metadata = {'kind': 'human-authored academic pretraining prose', 'publisher': 'OpenStax, Rice University',
                'book': 'Preparing for College Success', 'lead_author': 'Amy Baldwin',
                'revision': REVISION, 'license': 'CC BY 4.0', 'license_url': LICENSE,
                'license_source': RAW + 'LICENSE', 'sources': sources, 'outputs': {},
                'transformation': 'Extracted chapter title and prose paragraphs, omitted quotations, media, tables, exercises and footnotes, normalized whitespace, deduplicated paragraphs within each chapter and split by complete module.'}
    for split, chapters in splits.items():
        name = f'{split}.txt'
        data = ('\n\n'.join(chapters) + '\n').encode('utf-8')
        (output / name).write_bytes(data)
        metadata['outputs'][name] = {'sha256': sha256(data).hexdigest(), 'bytes': len(data)}
        print(f'{name}: {len(data):,} bytes')
    (output / 'provenance.json').write_text(json.dumps(metadata, indent=2) + '\n', encoding='utf-8')
    attribution = f'''# Corpus attribution

Excerpts adapted from *Preparing for College Success* by Amy Baldwin and contributing authors, OpenStax, Rice University. The source is the publisher’s [February 19, 2026 GitHub revision](https://github.com/{REPOSITORY}/tree/{REVISION}), which grants [CC BY 4.0]({RAW}LICENSE). No content from the later web edition is included. This use does not imply endorsement.

Text was extracted from the source chapters, whitespace was normalized, and complete chapters were assigned to train, validation, or test. See `provenance.json` for each source path and hash.
'''
    (output / 'ATTRIBUTION.md').write_text(attribution, encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--download', action='store_true', help='fetch the exact revision from the publisher’s GitHub repository')
    inputs.add_argument('--from-xml', type=Path, help='read the pinned source files in a local folder with path separators replaced by underscores')
    parser.add_argument('--output', type=Path, required=True, help='directory to create with the corpus and provenance')
    args = parser.parse_args()
    try:
        prepare(args.from_xml, args.output)
    except (OSError, ValueError, ET.ParseError) as exc:
        parser.exit(1, f'Corpus preparation failed: {exc}\n')


if __name__ == '__main__':
    main()
