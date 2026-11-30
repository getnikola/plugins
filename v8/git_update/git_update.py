# -*- coding: utf-8 -*-

# Copyright © 2026 Mike Evans with credit to Puneeth Chaganti.
# I copied much of this code from his deploy_hooks plugin.

# Permission is hereby granted, free of charge, to any
# person obtaining a copy of this software and associated
# documentation files (the "Software"), to deal in the
# Software without restriction, including without limitation
# the rights to use, copy, modify, merge, publish,
# distribute, sublicense, and/or sell copies of the
# Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice
# shall be included in all copies or substantial portions of
# the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY
# KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
# WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR
# PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS
# OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR
# OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
# OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE
# SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

import os
import subprocess
import sys

from blinker import signal
import git
from git import Actor, Repo
from nikola.plugin_categories import SignalHandler
from nikola.utils import get_logger, STDERR_HANDLER


class GitUpdate(SignalHandler):
    """ Commit new or modified posts to git when running nikola build.
    """

    name = 'git_update'

    def update_git(self, event):
        """ Add and commit new/modified files to the sites git repo.
        @param event which looks something like:
        {'source': 'posts/filename.adoc',
        'dest': 'cache/posts/filename.html',
        'post': <Post: 'posts/filename.adoc' 27bd9f4c86a184d477d2267a2c0b4cf1>,
        'lang': 'en'}
        """
        source_file = event['source']
        commit_message = self.site.config.get('GIT_COMMIT_MESSAGE', False)
        self.logger.info(commit_message)
        if commit_message is False: # Set a default commit message
            commit_message = "Committed"
        try:  # Get the base path of the repo.
            git_repo = git.Repo(os.getcwd(), search_parent_directories=True) #
        except InvalidGitRepositoryError as e:
             self.logger.warning("This site does not have a git repo! Cannot continue")
             return
        git_root = git_repo.git.rev_parse("--show-toplevel")
        repo = Repo(git_root)
        blog_author = self.site.config.get('BLOG_AUTHOR', True)
        blog_email = self.site.config.get('BLOG_EMAIL', True)
        index = repo.index
        index.add('nikola/posts')
        author = Actor(blog_author, blog_email)
        committer =  author #Actor(blog_author, blog_email) # Assumes committer is also blog author
        index.commit(f"{commit_message} {source_file}", author=author, committer=committer)
        self.logger.info(f"Committed {source_file} to git.")



    def set_site(self, site):
        """ The entry point for SignalHandler plugins """
        self.site = site
        self.logger = get_logger(self.name, STDERR_HANDLER)
        #ready = signal('deployed')
        #ready.connect(self.run_hooks)
        compiled = signal('compiled')
        compiled.connect(self.update_git)
