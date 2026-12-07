from pathlib import Path
from playwright.sync_api import sync_playwright
import json
html=Path(__file__).with_name('index.html').read_text()
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
    page=browser.new_page(); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
    mock = """<script>window.fetch=async (url)=>({ok:true,status:200,json:async()=>({'/api/state':{values:{},revs:{}},'/api/notion/books':{highlights:[{id:'sample',title:'Example Book',author:'Example Author',text:'Moral intuition precedes strategic reasoning',notion_url:'https://example.org/book',source_url:'https://example.org/highlight',location:'Location 12'}]},'/api/config':{journals:{},topics:{},date:'2026-12-03'},'/api/five/status':{edition:null,revision:0,job:{running:false},history:[]}}[url]||{ideas:[{id:'research',title:'Moral intuition and reasoning',active_research:true,url:'https://example.org/idea'}]})});</script>"""
    page.set_content(html.replace('<script>',mock+'<script>',1));page.locator('[data-pillar=Discover]').wait_for(timeout=5000)
    page.locator('#archiveCard .book-archive').get_by_text('Example Book',exact=True).wait_for(timeout=5000)
    assert page.locator('#archiveCard .book-archive').get_by_text('Original highlight').get_attribute('href')=='https://example.org/highlight'
    page.evaluate("window.originalHero=document.querySelector('.today-hero');window.originalCards=document.querySelector('.principle-nav')")
    for pillar,visible,absent in [('Discover','#fiveCards',['#clinicalRecall','#activeResearch']),('Connect','#activeResearch',['#fiveCards','#clinicalRecall']),('Retain','#clinicalRecall',['#fiveCards','#activeResearch'])]:
        if pillar=='Discover':page.locator('[data-pillar=Discover]').click()
        else:page.locator(f'[data-pillar={pillar}]').click()
        assert page.evaluate("window.originalHero===document.querySelector('.today-hero') && window.originalCards===document.querySelector('.principle-nav')")
        assert page.locator(f'[data-pillar={pillar}]').get_attribute('aria-selected')=='true'
        assert page.locator('#homeContent '+visible).count()==1
        assert page.locator('#homeContent').is_visible()
        assert page.locator(visible).count()==1
        if pillar=='Connect':
            page.locator('#bookConnections summary').get_by_text('Moral intuition and reasoning',exact=False).wait_for(timeout=5000)
            page.locator('#bookConnections summary').click()
            assert page.locator('#bookConnections').get_by_text('Example Book',exact=True).is_visible()
        assert all(page.locator(x).count()==0 for x in absent)
        assert 'active' in page.locator(f'[data-tab={pillar}]').get_attribute('class')
    page.locator('[data-tab=Today]').click();assert page.locator('[data-pillar=Discover]').count()==1
    assert page.locator('#fiveCards').count()==0
    assert page.locator('#todayBriefing').count()==1 and page.locator('#briefMetrics').count()==1 and page.locator('#archiveCard').count()==1
    page.locator('[data-tab=Settings]').click();assert page.locator('.today-hero').count()==0
    page.locator('[data-tab=Retain]').click();assert page.locator('.today-hero').count()==1 and page.locator('#homeContent #clinicalRecall').count()==1
    assert not errors,errors
    browser.close()
print('Browser navigation checks passed (mocked API).')
