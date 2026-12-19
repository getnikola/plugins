This is a signal handling plugin that updates the git repo of your site
when you run nikola build.
New or modified pages are added to and committed to your site's git repo.

It does not push to your remote origin if you have one.
I assume that if you have set that up you will want do that manually after
confirming the commits.
This merely serves to add pages automatically, because we all forget to do
that, right?

It assumes you have your nikola site is in a git repository.

