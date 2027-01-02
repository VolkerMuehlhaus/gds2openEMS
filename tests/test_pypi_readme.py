# The text of the PyPI page (scripts/build_pypi_readme.py): relative links work on GitHub only, so the page must have
# none, and every link into the repository must name a file that exists.

import importlib.util
import os
import re

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, 'scripts', 'build_pypi_readme.py')


@pytest.fixture(scope='module')
def script():
    spec = importlib.util.spec_from_file_location('build_pypi_readme', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_links_are_relative_to_their_file(script):
    page, raw = script.PAGE_BASE, script.RAW_BASE
    for source, text, expected in (
            ('doc/CHANGES.md', '[a](FAQ.md#b)', f'[a]({page}doc/FAQ.md#b)'),
            ('doc/CHANGES.md', '[`a`](../more_examples/README.md)', f'[`a`]({page}more_examples/README.md)'),
            ('doc/CHANGES.md', '[a](#b)', f'[a]({page}doc/CHANGES.md#b)'),
            ('README.md', '[a](./doc/FAQ.md) [b](doc/)', f'[a]({page}doc/FAQ.md) [b]({page}doc)'),
            ('README.md', '[![a](doc/png/premesh.png)](README.md)',
             f'[![a]({raw}doc/png/premesh.png)]({page}README.md)')):
        assert script.rewrite_relative_links(text, source) == expected


@pytest.mark.parametrize('text', ['[a](https://github.com/x#y)', '<https://github.com>', '`d[0](x)`',
                                  '```python\nd[0](x)\n```'])
def test_web_links_and_code_stay(script, text):
    assert script.rewrite_relative_links(text, 'doc/CHANGES.md') == text


def test_page_has_only_absolute_links_that_exist(script, monkeypatch, tmp_path, capsys):
    """The page as it would be uploaded now"""
    written = tmp_path / 'README_pypi.md'
    real_open = open
    monkeypatch.setattr(script, 'open', lambda path, mode='r', **kw: real_open(
        written if 'w' in mode else path, mode, **kw), raising=False)
    script.main()
    assert 'WARNING' not in capsys.readouterr().out
    links = re.findall(r'\]\(([^)\s]+)', written.read_text(encoding='utf-8'))
    assert links and all(link.startswith('https://') for link in links)
