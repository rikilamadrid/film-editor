#!/usr/bin/env python3
"""Prepare Adobe recipes from existing motion-kit art direction; never runs an app."""
import argparse
import json
from pathlib import Path
import adobe_ae
import adobe_ps


def prepare(app, recipe, style, content, out, project):
    palette = style['palette']
    font = style['type']['display']['font']
    if app == 'after-effects' and recipe in adobe_ae.composite.COMPOSITE:
        mapped = {'ink': palette['ink'], 'accent': palette['accent'], 'font': font}
        if palette.get('ground'):
            mapped['paper'] = palette['ground']
        return str(adobe_ae.build(recipe, out, content=content, style=mapped, project=project))
    if app == 'after-effects':
        mapped = {'foreground': palette['ink'], 'accent': palette['accent'], 'font': font}
        return str(adobe_ae.build(recipe, out, content=content, style=mapped, project=project))
    if app != 'photoshop' or recipe != 'editorial_cover':
        raise ValueError('unsupported application/recipe')
    mapped = {'background': palette['ground'].lstrip('#'), 'ink': palette['ink'].lstrip('#'),
              'accent': palette['accent'].lstrip('#'), 'font': font}
    mapped.update(content)
    return adobe_ps.build(mapped, out, project)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('app',choices=['after-effects','photoshop']);p.add_argument('recipe')
    for key in ('style','out','project'):
        p.add_argument('--'+key,required=True)
    p.add_argument('--content')
    a=p.parse_args()
    try:
        style=json.loads(Path(a.style).read_text())
        content=json.loads(Path(a.content).read_text()) if a.content else {}
        print(json.dumps(prepare(a.app,a.recipe,style,content,a.out,a.project),indent=2))
    except (ValueError,TypeError,KeyError,OSError) as e:
        p.exit(2,str(e)+'\n')


if __name__=='__main__':main()
