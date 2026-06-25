import requests
import re
import json
import html2text
import os

DEFAULT_USER_AGENT = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_6) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/13.1.2 Safari/605.1.15'

class Config:
	def __init__(self, user_agent=DEFAULT_USER_AGENT, download_image=False, asset_path='.', cookie=''):
		self.user_agent = user_agent
		self.download_image = download_image
		self.asset_path = os.path.expanduser(asset_path)
		self.cookie = cookie

class Article:
	def __init__(self, article_id, config):
		article_json = request_json(article_id, config.user_agent, config.cookie)

		self.id = article_json['id']
		self.title = article_json['title']
		self.created = article_json['created']
		self.updated = article_json['updated']
		content = article_json['content']
		self.content, equations = preprocess_content(content, config.download_image, config.asset_path)
		converter = html2text.HTML2Text()
		converter.body_width = 0  # Disable line wrapping to keep paragraphs intact
		markdown = converter.handle(self.content)
		self.markdown = postprocess_markdown(markdown, equations)

def request_json(article_id, user_agent, cookie=''):
	# The api.zhihu.com endpoint now rejects scripted requests, so we parse the
	# article data embedded in the web page (the `js-initialData` JSON blob).
	article_url = f'https://zhuanlan.zhihu.com/p/{article_id}'
	headers = { 'user-agent': user_agent }
	if cookie:
		headers['cookie'] = cookie
	response = requests.get(article_url, headers=headers)

	if response.status_code != 200:
		raise RuntimeError(
			f'Failed to fetch article {article_id}: HTTP {response.status_code}.\n'
			'Zhihu blocks anonymous requests. Pass a logged-in cookie via the '
			'-c/--cookie option (copy the Cookie header from your browser).'
		)

	match = re.search(
		r'<script id="js-initialData" type="text/json">(.*?)</script>',
		response.text, re.S)
	if not match:
		raise RuntimeError(
			f'Failed to parse article {article_id}: article data not found in page.\n'
			'The cookie may be invalid or expired. Copy a fresh Cookie header from '
			'a logged-in browser session and pass it via -c/--cookie.'
		)

	articles = json.loads(match.group(1))['initialState']['entities']['articles']
	article_json = articles.get(article_id) or next(iter(articles.values()))

	if 'id' not in article_json:
		raise RuntimeError(f'Failed to load article {article_id}: unexpected data format.')
	return article_json

def preprocess_content(content, download_image, asset_path):
	# Replace equations with placeholders before html2text, then re-inject the raw
	# LaTeX afterwards. html2text would otherwise escape backslashes (e.g. turning
	# the line break `\\` into `\\\`), corrupting the formulas.
	equations = []
	latex_pattern = r'<img[^>]*?src="https://www\.zhihu\.com/equation\?tex=[^"]*?"[^>]*?alt="(.*?)"[^>]*?/>'
	def latex_repl(matchobj):
		equations.append(matchobj.group(1).strip())
		return f'@@EQ{len(equations) - 1}@@'
	content = re.sub(latex_pattern, latex_repl, content)
	if download_image:
		image_pattern = r'<img src="(https?.+?)".+?/>'
		def image_repl(matchobj):
			image_url = matchobj.group(1)
			image_title = image_url.split('/')[-1]
			image_download_path = os.path.join(asset_path, image_title)
			image = requests.get(image_url).content
			with open(image_download_path, 'wb') as image_file:
				image_file.write(image)
			return f'<img src="{image_download_path}">'
		content = re.sub(image_pattern, image_repl, content)
	return content, equations

def postprocess_markdown(markdown, equations):
	def eq_repl(matchobj):
		tex = equations[int(matchobj.group(1))]
		# `\tag` is only valid in display math; render tagged equations as a
		# standalone block, otherwise KaTeX/MathJax cannot parse them inline.
		if '\\tag' in tex:
			return f'\n\n$$\n{tex}\n$$\n\n'
		return f'${tex}$'
	markdown = re.sub(r'@@EQ(\d+)@@', eq_repl, markdown)
	markdown = re.sub(r'^#+[ \t]*$\n?', '', markdown, flags=re.M)  # Drop empty headings
	markdown = re.sub(r'(?:[ \t]*\n){3,}', '\n\n', markdown)  # Collapse blank-line runs
	return markdown.strip() + '\n'
