__filename__ = "daemon_post.py"
__author__ = "Bob Mottram"
__license__ = "AGPL3+"
__version__ = "1.7.0"
__maintainer__ = "Bob Mottram"
__email__ = "bob@libreserver.org"
__status__ = "Production"
__module_group__ = "Daemon"

import time
import errno
import json
from socket import error as SocketError
from src.flags import is_corporate
from src.utils import string_starts_with
from src.utils import is_yggdrasil_address
from src.utils import replace_strings
from src.utils import string_ends_with
from src.utils import get_config_param
from src.utils import decoded_host
from src.utils import get_new_post_endpoints
from src.utils import local_actor_url
from src.utils import contains_invalid_chars
from src.utils import remove_id_ending
from src.utils import check_bad_path
from src.mitm import detect_mitm
from src.blocking import contains_military_domain
from src.blocking import contains_government_domain
from src.blocking import contains_bluesky_domain
from src.blocking import contains_nostr_domain
from src.crawlers import blocked_user_agent
from src.session import get_session_for_domain
from src.session import establish_session
from src.fitnessFunctions import fitness_performance
from src.shares import update_shared_item_federation_token
from src.inbox import inbox_message_has_params
from src.inbox import inbox_permitted_message
from src.httpsig import getheader_signature_input
from src.httpcodes import http_200
from src.httpcodes import http_400
from src.httpcodes import http_402
from src.httpcodes import http_403
from src.httpcodes import http_404
from src.httpcodes import http_503
from src.httpcodes import http_413
from src.httpheaders import contains_suspicious_headers
from src.httpheaders import update_headers_catalog
from src.httpheaders import redirect_headers
from src.daemon_utils import log_path_string
from src.daemon_utils import log_epicyon_instances
from src.daemon_utils import get_user_agent
from src.daemon_utils import post_to_outbox
from src.daemon_utils import update_inbox_queue
from src.daemon_utils import is_authorized
from src.daemon_post_login import post_login_screen
from src.daemon_post_receive import receive_new_post
from src.daemon_post_profile import profile_edit
from src.daemon_post_person_options import person_options2
from src.daemon_post_search import receive_search_query
from src.daemon_post_moderator import moderator_actions
from src.daemon_post_confirm import follow_confirm2
from src.daemon_post_confirm import unfollow_confirm
from src.daemon_post_confirm import block_confirm2
from src.daemon_post_confirm import unblock_confirm
from src.daemon_post_newswire import newswire_update
from src.daemon_post_newswire import citations_update
from src.daemon_post_newswire import news_post_edit
from src.daemon_post_remove import remove_reading_status
from src.daemon_post_remove import remove_share
from src.daemon_post_remove import remove_wanted
from src.daemon_post_remove import receive_remove_post
from src.daemon_post_question import receive_vote
from src.daemon_post_theme import theme_designer_edit
from src.daemon_post_hashtags import set_hashtag_category2
from src.daemon_post_links import links_update
from src.daemon_post_image import receive_image_attachment
from src.daemon_post_keys import keyboard_shortcuts

# maximum number of posts in a hashtag feed
MAX_POSTS_IN_HASHTAG_FEED = 6

# maximum number of posts to list in outbox feed
MAX_POSTS_IN_FEED = 12


def _http_post_message_receive(self, message_list_json: {},
                               postreq_start_time, users_in_path: bool,
                               message_bytes) -> bool:
    """Receive message json via http POST
    Returns true if message is sent into queue
    """
    if not isinstance(message_list_json, dict):
        return False

    if self.path.endswith('/inbox') or \
       self.path == '/sharedInbox':
        if not inbox_message_has_params(message_list_json):
            if self.server.debug:
                print("DEBUG: inbox message doesn't have the " +
                      "required parameters")
            self.send_response(403)
            self.end_headers()
            return False

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'inbox_message_has_params',
                        self.server.debug)

    if not self.server.unit_test:
        if not inbox_permitted_message(self.server.domain,
                                       message_list_json,
                                       self.server.federation_list):
            if self.server.debug:
                # https://www.youtube.com/watch?v=K3PrSj9XEu4
                print('DEBUG: Ah Ah Ah')
            self.send_response(403)
            self.end_headers()
            return False

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'inbox_permitted_message',
                        self.server.debug)

    if self.server.debug:
        print('INBOX: POST saving to inbox queue')
    if users_in_path:
        path_users_section = self.path.split('/users/')[1]
        if '/' not in path_users_section:
            if self.server.debug:
                print('INBOX: This is not a users endpoint')
        else:
            self.post_to_nickname = path_users_section.split('/')[0]
            if self.post_to_nickname:
                queue_status = \
                    update_inbox_queue(self, self.post_to_nickname,
                                       message_list_json, message_bytes,
                                       self.server.debug)
                if queue_status in range(0, 4):
                    return False
                if self.server.debug:
                    print('INBOX: update_inbox_queue exited ' +
                          'without doing anything')
            else:
                if self.server.debug:
                    print('INBOX: self.post_to_nickname is None')
        self.send_response(403)
        self.end_headers()
        return False
    if self.path in ('/sharedInbox', '/inbox'):
        if self.server.debug:
            print('INBOX: POST to shared inbox')
        queue_status = \
            update_inbox_queue(self, 'inbox', message_list_json,
                               message_bytes,
                               self.server.debug)
        if queue_status in range(0, 4):
            return False
    http_200(self)
    return True


def daemon_http_post(self) -> None:
    """HTTP POST handler
    """
    if self.server.starting_daemon:
        return
    # if self.server.checking_path_post:
    #     http_503(self)
    #     return
    curr_path_str: str = self.path
    self.server.checking_path_post = True
    if check_bad_path(curr_path_str,
                      self.server.allow_local_network_access):
        print('WARN: bad path POST ' + curr_path_str)
        http_400(self)
        self.server.checking_path_post = False
        return
    self.server.checking_path_post = False

    proxy_type = self.server.proxy_type
    postreq_start_time = time.time()

    if self.server.debug:
        print('DEBUG: POST to ' + self.server.base_dir +
              ' path: ' + curr_path_str + ' busy: ' +
              str(self.server.postreq_busy))

    update_headers_catalog(self.server.base_dir,
                           self.server.headers_catalog,
                           self.headers)

    mitm = detect_mitm(self)
    if mitm:
        print('DEBUG: MITM on HTTP POST, ' +
              str(self.headers).replace('\n', ' '))

    # headers used by LLM scrapers
    if 'oai-host-hash' in self.headers:
        print('POST HTTP LLM scraper bounced: ' +
              str(self.headers).replace('\n', ' '))
        http_402(self)
        return

    # suspicious headers
    if contains_suspicious_headers(self.headers):
        print('POST HTTP suspicious headers 2 ' +
              str(self.headers).replace('\n', ' '))
        http_403(self)
        return

    # config.json should not be accessible
    if curr_path_str.startswith('/config.json'):
        print('POST HTTP Attempt to post configuration file ' + curr_path_str)
        http_404(self, 146)
        return

    # accounts directory should not be accessible
    if curr_path_str.startswith('/accounts/'):
        if not string_starts_with(curr_path_str,
                                  ('/accounts/avatars',
                                   '/accounts/headers')):
            print('POST HTTP Attempt to post accounts file ' + curr_path_str)
            http_404(self, 146)
            return

    # php
    if curr_path_str.endswith('.php'):
        print('POST HTTP Attempt to access PHP file ' + curr_path_str)
        http_404(self, 146)
        return

    # py
    if curr_path_str.endswith('.py'):
        print('POST HTTP Attempt to access Python file ' + curr_path_str)
        http_404(self, 146)
        return

    calling_domain = self.server.domain_full
    if self.server.log_paths:
        log_path_string(self.server.base_dir, 'POST ' + curr_path_str)

    if self.headers.get('Host'):
        calling_domain = decoded_host(self.headers['Host'])
        if self.server.onion_domain:
            if calling_domain not in (self.server.domain,
                                      self.server.domain_full,
                                      self.server.onion_domain):
                print('POST domain blocked: ' + calling_domain)
                http_400(self)
                return
        elif self.server.i2p_domain:
            if calling_domain not in (self.server.domain,
                                      self.server.domain_full,
                                      self.server.i2p_domain):
                print('POST domain blocked: ' + calling_domain)
                http_400(self)
                return
        elif self.server.yggdrasil_domain:
            if calling_domain not in (self.server.domain,
                                      self.server.domain_full,
                                      self.server.yggdrasil_domain):
                print('POST domain blocked: ' + calling_domain)
                http_400(self)
                return
        else:
            if calling_domain not in (self.server.domain,
                                      self.server.domain_full):
                print('POST domain blocked: ' + calling_domain)
                http_400(self)
                return

    curr_time_postreq = int(time.time() * 1000)
    if self.server.postreq_busy:
        if curr_time_postreq - self.server.last_postreq < 500:
            self.send_response(429)
            self.end_headers()
            return
    self.server.postreq_busy = True
    self.server.last_postreq = curr_time_postreq

    if self.headers.get('Server'):
        if is_corporate(self.headers['Server']):
            print('POST HTTP Corporate leech bounced: ' +
                  self.headers['Server'])
            http_402(self)
            self.server.postreq_busy = False
            return

    if contains_invalid_chars(str(self.headers)):
        print('POST HTTP headers contain invalid characters ' +
              str(self.headers).replace('\n', ' '))
        http_403(self)
        self.server.postreq_busy = False
        return

    ua_str = get_user_agent(self)

    invalid_user_agent: bool = False
    if not ua_str:
        invalid_user_agent = True
    else:
        # if user agent is just spaces
        if not ua_str.strip():
            invalid_user_agent = True
    if invalid_user_agent:
        print('POST no user agent ' +
              str(self.headers).replace('\n', ' ') + ' Path: ' +
              str(curr_path_str))
        http_400(self)
        return

    if 'Epicyon/' in ua_str:
        log_epicyon_instances(self.server.base_dir, ua_str,
                              self.server.known_epicyon_instances)

    block, self.server.blocked_cache_last_updated, _ = \
        blocked_user_agent(calling_domain, ua_str,
                           self.server.news_instance,
                           self.server.debug,
                           self.server.user_agents_blocked,
                           self.server.blocked_cache_last_updated,
                           self.server.base_dir,
                           self.server.blocked_cache,
                           self.server.block_federated,
                           self.server.blocked_cache_update_secs,
                           self.server.crawlers_allowed,
                           self.server.known_bots,
                           curr_path_str, self.server.block_military,
                           self.server.block_government,
                           self.server.block_bluesky,
                           self.server.block_nostr)
    if block:
        http_400(self)
        self.server.postreq_busy = False
        return

    if not self.headers.get('Content-type'):
        print('Content-type header missing')
        http_400(self)
        self.server.postreq_busy = False
        return

    curr_session, proxy_type = \
        get_session_for_domain(self.server, calling_domain)

    curr_session = \
        establish_session("POST", curr_session,
                          proxy_type, self.server)
    if not curr_session:
        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', 'create_session',
                            self.server.debug)
        http_404(self, 152)
        self.server.postreq_busy = False
        return

    # returns after this point should set postreq_busy to False

    # remove any trailing slashes from the path
    if not curr_path_str.endswith('confirm'):
        replacements = {
            '/outbox/': '/outbox',
            '/tlblogs/': '/tlblogs',
            '/inbox/': '/inbox',
            '/shares/': '/shares',
            '/wanted/': '/wanted',
            '/sharedInbox/': '/sharedInbox'
        }
        curr_path_str = replace_strings(curr_path_str, replacements)

    if curr_path_str == '/inbox':
        if not self.server.enable_shared_inbox:
            http_503(self)
            self.server.postreq_busy = False
            return

    cookie = None
    if self.headers.get('Cookie'):
        cookie = self.headers['Cookie']

    # check authorization
    authorized = is_authorized(self)
    if not authorized and self.server.debug:
        print('POST Not authorized')
        print(str(self.headers).replace('\n', ' '))

    # if this is a POST to the outbox then check authentication
    self.outbox_authenticated = False
    self.post_to_nickname = None

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'start',
                        self.server.debug)

    # POST to login screen, containing credentials
    login_paths: list[str] = (
        '/login', '/signin', '/signup', '/signon', '/register',
        '/join', '/create', '/subscription', '/subscribe',
        '/account/register', '/account/join', '/account/create',
        '/account/login', '/account/signin', '/account/signup',
        '/account/signon', '/account/subscribe',
        '/auth/register', '/auth/join', '/auth/create',
        '/auth/login', '/auth/signin', '/auth/signup',
        '/auth/signon'
    )
    if string_starts_with(curr_path_str, login_paths):
        post_login_screen(self, calling_domain, cookie,
                          self.server.base_dir,
                          self.server.http_prefix,
                          self.server.domain,
                          self.server.port,
                          ua_str, self.server.debug,
                          self.server.registration,
                          self.server.domain_full,
                          self.server.onion_domain,
                          self.server.i2p_domain,
                          self.server.yggdrasil_domain,
                          self.server.manual_follower_approval,
                          self.server.default_timeline)
        self.server.postreq_busy = False
        return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', '_login_screen',
                        self.server.debug)

    if authorized and curr_path_str.endswith('/sethashtagcategory'):
        set_hashtag_category2(self, calling_domain, cookie,
                              curr_path_str,
                              self.server.base_dir,
                              self.server.domain,
                              self.server.debug,
                              self.server.system_language,
                              self.server.http_prefix,
                              self.server.domain_full,
                              self.server.onion_domain,
                              self.server.i2p_domain,
                              self.server.yggdrasil_domain,
                              self.server.max_post_length)
        self.server.postreq_busy = False
        return

    # update of profile/avatar from web interface,
    # after selecting Edit button then Submit
    if authorized and curr_path_str.endswith('/profiledata'):
        profile_edit(self, calling_domain, cookie, curr_path_str,
                     self.server.base_dir, self.server.http_prefix,
                     self.server.domain,
                     self.server.domain_full,
                     self.server.onion_domain,
                     self.server.i2p_domain,
                     self.server.yggdrasil_domain,
                     self.server.debug,
                     self.server.allow_local_network_access,
                     self.server.system_language,
                     self.server.content_license_url,
                     curr_session,
                     proxy_type,
                     self.server.cached_webfingers,
                     self.server.person_cache,
                     self.server.project_version,
                     self.server.translate,
                     self.server.theme_name,
                     self.server.dyslexic_font,
                     self.server.peertube_instances,
                     self.server.loops_instances,
                     self.server.mitm_servers)
        self.server.postreq_busy = False
        return

    if authorized and curr_path_str.endswith('/linksdata'):
        links_update(self, calling_domain, cookie, curr_path_str,
                     self.server.base_dir, self.server.debug,
                     self.server.default_timeline,
                     self.server.allow_local_network_access,
                     self.server.http_prefix,
                     self.server.domain_full,
                     self.server.onion_domain,
                     self.server.i2p_domain,
                     self.server.yggdrasil_domain,
                     self.server.max_post_length)
        self.server.postreq_busy = False
        return

    if authorized and curr_path_str.endswith('/newswiredata'):
        newswire_update(self, calling_domain, cookie,
                        curr_path_str,
                        self.server.base_dir,
                        self.server.domain, self.server.debug,
                        self.server.default_timeline,
                        self.server.http_prefix,
                        self.server.domain_full,
                        self.server.onion_domain,
                        self.server.i2p_domain,
                        self.server.yggdrasil_domain,
                        self.server.max_post_length)
        self.server.postreq_busy = False
        return

    if authorized and curr_path_str.endswith('/citationsdata'):
        citations_update(self, calling_domain, cookie,
                         curr_path_str,
                         self.server.base_dir,
                         self.server.domain,
                         self.server.debug,
                         self.server.newswire,
                         self.server.http_prefix,
                         self.server.domain_full,
                         self.server.onion_domain,
                         self.server.i2p_domain,
                         self.server.yggdrasil_domain,
                         self.server.max_post_length)
        self.server.postreq_busy = False
        return

    if authorized and curr_path_str.endswith('/newseditdata'):
        news_post_edit(self, calling_domain, cookie, curr_path_str,
                       self.server.base_dir,
                       self.server.domain,
                       self.server.debug,
                       self.server.http_prefix,
                       self.server.domain_full,
                       self.server.onion_domain,
                       self.server.i2p_domain,
                       self.server.yggdrasil_domain,
                       self.server.news_instance,
                       self.server.max_post_length,
                       self.server.system_language,
                       self.server.recent_posts_cache,
                       self.server.newswire)
        self.server.postreq_busy = False
        return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', '_news_post_edit',
                        self.server.debug)

    users_in_path: bool = False
    if '/users/' in curr_path_str:
        users_in_path = True

    # moderator action buttons
    if authorized and users_in_path and \
       curr_path_str.endswith('/moderationaction'):
        moderator_actions(self,
                          curr_path_str, calling_domain, cookie,
                          self.server.base_dir,
                          self.server.http_prefix,
                          self.server.domain,
                          self.server.port,
                          self.server.debug,
                          self.server.domain_full,
                          self.server.onion_domain,
                          self.server.i2p_domain,
                          self.server.yggdrasil_domain,
                          self.server.translate,
                          self.server.system_language,
                          self.server.signing_priv_key_pem,
                          self.server.block_federated,
                          self.server.theme_name,
                          self.server.access_keys,
                          self.server.person_cache,
                          self.server.recent_posts_cache,
                          self.server.blocked_cache,
                          self.server.mitm_servers)
        self.server.postreq_busy = False
        return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', '_moderator_actions',
                        self.server.debug)

    search_for_emoji: bool = False
    if curr_path_str.endswith('/searchhandleemoji'):
        search_for_emoji = True
        curr_path_str = curr_path_str.replace('/searchhandleemoji',
                                              '/searchhandle')
        if self.server.debug:
            print('DEBUG: searching for emoji')
            print('authorized: ' + str(authorized))

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'searchhandleemoji',
                        self.server.debug)

    # a search was made
    if ((authorized or search_for_emoji) and
        (curr_path_str.endswith('/searchhandle') or
         '/searchhandle?page=' in curr_path_str)):
        receive_search_query(self, calling_domain, cookie,
                             authorized, curr_path_str,
                             self.server.base_dir,
                             self.server.http_prefix,
                             self.server.domain,
                             self.server.domain_full,
                             self.server.port,
                             search_for_emoji,
                             self.server.onion_domain,
                             self.server.i2p_domain,
                             self.server.yggdrasil_domain,
                             postreq_start_time,
                             self.server.debug,
                             curr_session,
                             proxy_type, MAX_POSTS_IN_HASHTAG_FEED,
                             MAX_POSTS_IN_FEED,
                             self.server.default_timeline,
                             self.server.account_timezone,
                             self.server.bold_reading,

                             self.server.recent_posts_cache,
                             self.server.max_recent_posts,
                             self.server.translate,
                             self.server.cached_webfingers,
                             self.server.person_cache,
                             self.server.project_version,
                             self.server.yt_replace_domain,
                             self.server.twitter_replacement_domain,
                             self.server.show_published_date_only,
                             self.server.peertube_instances,
                             self.server.loops_instances,
                             self.server.allow_local_network_access,
                             self.server.theme_name,
                             self.server.system_language,
                             self.server.max_like_count,
                             self.server.signing_priv_key_pem,
                             self.server.cw_lists,
                             self.server.lists_enabled,
                             self.server.dogwhistles,
                             self.server.map_format,
                             self.server.access_keys,
                             self.server.min_images_for_accounts,
                             self.server.buy_sites,
                             self.server.auto_cw_cache,
                             self.server.instance_only_skills_search,
                             self.server.key_shortcuts,
                             self.server.max_shares_on_profile,
                             self.server.no_of_books,
                             self.server.shared_items_federated_domains,
                             ua_str, self.server.mitm_servers,
                             self.server.instance_software)
        self.server.postreq_busy = False
        return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'receive_search_query',
                        self.server.debug)

    if not authorized:
        if curr_path_str.endswith('/rmpost'):
            print('ERROR: attempt to remove post was not authorized. ' +
                  curr_path_str)
            http_400(self)
            self.server.postreq_busy = False
            return
    else:
        # a vote/question/poll is posted
        if curr_path_str.endswith('/question') or \
           '/question?page=' in curr_path_str or \
           '/question?firstpost=' in curr_path_str or \
           '/question?lastpost=' in curr_path_str:
            receive_vote(self, calling_domain, cookie,
                         curr_path_str,
                         self.server.http_prefix,
                         self.server.domain,
                         self.server.domain_full,
                         self.server.port,
                         self.server.onion_domain,
                         self.server.i2p_domain,
                         self.server.yggdrasil_domain,
                         curr_session,
                         proxy_type,
                         self.server.base_dir,
                         self.server.city,
                         self.server.person_cache,
                         self.server.debug,
                         self.server.system_language,
                         self.server.low_bandwidth,
                         self.server.dm_license_url,
                         self.server.content_license_url,
                         self.server.translate,
                         self.server.max_replies,
                         self.server.project_version,
                         self.server.recent_posts_cache,
                         self.server.default_timeline,
                         self.server.auto_cw_cache)
            self.server.postreq_busy = False
            return

        # removes a shared item
        if curr_path_str.endswith('/rmshare'):
            remove_share(self, calling_domain, cookie,
                         authorized, curr_path_str,
                         self.server.base_dir,
                         self.server.http_prefix,
                         self.server.domain_full,
                         self.server.onion_domain,
                         self.server.i2p_domain,
                         self.server.yggdrasil_domain,
                         curr_session, proxy_type,
                         self.server.person_cache,
                         self.server.max_shares_on_profile,
                         self.server.project_version)
            self.server.postreq_busy = False
            return

        # removes a wanted item
        if curr_path_str.endswith('/rmwanted'):
            remove_wanted(self, calling_domain, cookie,
                          authorized, curr_path_str,
                          self.server.base_dir,
                          self.server.http_prefix,
                          self.server.domain_full,
                          self.server.onion_domain,
                          self.server.i2p_domain,
                          self.server.yggdrasil_domain)
            self.server.postreq_busy = False
            return

        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', 'remove_wanted',
                            self.server.debug)

        # removes a post
        if curr_path_str.endswith('/rmpost'):
            if '/users/' not in curr_path_str:
                print('ERROR: attempt to remove post ' +
                      'was not authorized. ' + curr_path_str)
                http_400(self)
                self.server.postreq_busy = False
                return
        if curr_path_str.endswith('/rmpost'):
            receive_remove_post(self, calling_domain, cookie,
                                curr_path_str,
                                self.server.base_dir,
                                self.server.http_prefix,
                                self.server.domain,
                                self.server.domain_full,
                                self.server.onion_domain,
                                self.server.i2p_domain,
                                self.server.yggdrasil_domain,
                                curr_session, proxy_type)
            self.server.postreq_busy = False
            return

        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', '_remove_post',
                            self.server.debug)

        # decision to follow in the web interface is confirmed
        if curr_path_str.endswith('/followconfirm'):
            follow_confirm2(self, calling_domain, cookie,
                            curr_path_str,
                            self.server.base_dir,
                            self.server.http_prefix,
                            self.server.domain,
                            self.server.domain_full,
                            self.server.port,
                            self.server.onion_domain,
                            self.server.i2p_domain,
                            self.server.yggdrasil_domain,
                            self.server.debug,
                            curr_session,
                            proxy_type, self.server.translate,
                            self.server.system_language,
                            self.server.signing_priv_key_pem,
                            self.server.block_federated,
                            self.server.federation_list,
                            self.server.send_threads,
                            self.server.post_log,
                            self.server.cached_webfingers,
                            self.server.person_cache,
                            self.server.project_version,
                            self.server.sites_unavailable,
                            self.server.mitm_servers)
            self.server.postreq_busy = False
            return

        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', 'follow_confirm2',
                            self.server.debug)

        # remove a reading status from the profile screen
        if curr_path_str.endswith('/removereadingstatus'):
            remove_reading_status(self, calling_domain, cookie,
                                  curr_path_str,
                                  self.server.base_dir,
                                  self.server.http_prefix,
                                  self.server.domain_full,
                                  self.server.onion_domain,
                                  self.server.i2p_domain,
                                  self.server.yggdrasil_domain,
                                  self.server.debug,
                                  self.server.books_cache)
            self.server.postreq_busy = False
            return

        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', 'remove_reading_status',
                            self.server.debug)

        # decision to unfollow in the web interface is confirmed
        if curr_path_str.endswith('/unfollowconfirm'):
            unfollow_confirm(self, calling_domain, cookie,
                             curr_path_str,
                             self.server.base_dir,
                             self.server.http_prefix,
                             self.server.domain,
                             self.server.domain_full,
                             self.server.port,
                             self.server.onion_domain,
                             self.server.i2p_domain,
                             self.server.yggdrasil_domain,
                             self.server.debug,
                             curr_session, proxy_type,
                             self.server.person_cache)
            self.server.postreq_busy = False
            return

        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', 'unfollow_confirm',
                            self.server.debug)

        # decision to unblock in the web interface is confirmed
        if curr_path_str.endswith('/unblockconfirm'):
            unblock_confirm(self, calling_domain, cookie,
                            curr_path_str,
                            self.server.base_dir,
                            self.server.http_prefix,
                            self.server.domain,
                            self.server.domain_full,
                            self.server.port,
                            self.server.onion_domain,
                            self.server.i2p_domain,
                            self.server.yggdrasil_domain,
                            self.server.debug)
            self.server.postreq_busy = False
            return

        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', 'unblock_confirm',
                            self.server.debug)

        # decision to block in the web interface is confirmed
        if curr_path_str.endswith('/blockconfirm'):
            block_confirm2(self, calling_domain, cookie,
                           curr_path_str,
                           self.server.base_dir,
                           self.server.http_prefix,
                           self.server.domain,
                           self.server.domain_full,
                           self.server.port,
                           self.server.onion_domain,
                           self.server.i2p_domain,
                           self.server.yggdrasil_domain,
                           self.server.debug)
            self.server.postreq_busy = False
            return

        fitness_performance(postreq_start_time, self.server.fitness,
                            '_POST', 'block_confirm2',
                            self.server.debug)

        # an option was chosen from src.person options screen
        # view/follow/block/report
        if curr_path_str.endswith('/personoptions'):
            person_options2(self, curr_path_str,
                            calling_domain, cookie,
                            self.server.base_dir,
                            self.server.http_prefix,
                            self.server.domain,
                            self.server.domain_full,
                            self.server.port,
                            self.server.onion_domain,
                            self.server.i2p_domain,
                            self.server.yggdrasil_domain,
                            self.server.debug,
                            curr_session,
                            authorized,
                            self.server.show_published_date_only,
                            self.server.allow_local_network_access,
                            self.server.access_keys,
                            self.server.key_shortcuts,
                            self.server.signing_priv_key_pem,
                            self.server.twitter_replacement_domain,
                            self.server.peertube_instances,
                            self.server.loops_instances,
                            self.server.yt_replace_domain,
                            self.server.cached_webfingers,
                            self.server.recent_posts_cache,
                            self.server.account_timezone,
                            self.server.proxy_type,
                            self.server.bold_reading,
                            self.server.min_images_for_accounts,
                            self.server.max_shares_on_profile,
                            self.server.max_recent_posts,
                            self.server.translate,
                            self.server.person_cache,
                            self.server.project_version,
                            self.server.default_timeline,
                            self.server.theme_name,
                            self.server.system_language,
                            self.server.max_like_count,
                            self.server.cw_lists,
                            self.server.lists_enabled,
                            self.server.dogwhistles,
                            self.server.buy_sites,
                            self.server.no_of_books,
                            self.server.auto_cw_cache,
                            self.server.default_post_language,
                            self.server.newswire,
                            self.server.block_federated,
                            self.server.mitm_servers,
                            ua_str,
                            self.server.instance_software)
            self.server.postreq_busy = False
            return

        # Change the key shortcuts
        if users_in_path and \
           curr_path_str.endswith('/changeAccessKeys'):
            nickname = curr_path_str.split('/users/')[1]
            if '/' in nickname:
                nickname = nickname.split('/')[0]
            if ':' in nickname:
                nickname = nickname.split(':')[0]
            if ':' in nickname:
                nickname = nickname.split(':')[0]

            if not self.server.key_shortcuts.get(nickname):
                access_keys = self.server.access_keys
                self.server.key_shortcuts[nickname] = access_keys.copy()
            access_keys = self.server.key_shortcuts[nickname]

            keyboard_shortcuts(self, calling_domain, cookie,
                               self.server.base_dir,
                               self.server.http_prefix,
                               nickname,
                               self.server.domain,
                               self.server.domain_full,
                               self.server.onion_domain,
                               self.server.i2p_domain,
                               self.server.yggdrasil_domain,
                               access_keys,
                               self.server.default_timeline,
                               self.server.access_keys,
                               self.server.key_shortcuts)
            self.server.postreq_busy = False
            return

        # theme designer submit/cancel button
        if users_in_path and \
           curr_path_str.endswith('/changeThemeSettings'):
            nickname = curr_path_str.split('/users/')[1]
            if '/' in nickname:
                nickname = nickname.split('/')[0]
            if ':' in nickname:
                nickname = nickname.split(':')[0]
            if ':' in nickname:
                nickname = nickname.split(':')[0]

            if not self.server.key_shortcuts.get(nickname):
                access_keys = self.server.access_keys
                self.server.key_shortcuts[nickname] = access_keys.copy()
            access_keys = self.server.key_shortcuts[nickname]
            allow_local_network_access = \
                self.server.allow_local_network_access

            theme_designer_edit(self, calling_domain, cookie,
                                self.server.base_dir,
                                self.server.http_prefix,
                                nickname,
                                self.server.domain,
                                self.server.domain_full,
                                self.server.onion_domain,
                                self.server.i2p_domain,
                                self.server.yggdrasil_domain,
                                self.server.default_timeline,
                                self.server.theme_name,
                                allow_local_network_access,
                                self.server.system_language,
                                self.server.dyslexic_font)
            self.server.postreq_busy = False
            return

    # update the shared item federation token for the calling domain
    # if it is within the permitted federation
    if self.headers.get('Origin') and \
       self.headers.get('SharesCatalog'):
        if self.server.debug:
            print('SharesCatalog header: ' + self.headers['SharesCatalog'])
        if not self.server.shared_items_federated_domains:
            si_domains_str = \
                get_config_param(self.server.base_dir,
                                 'sharedItemsFederatedDomains')
            if si_domains_str:
                if self.server.debug:
                    print('Loading shared items federated domains list')
                si_domains_list = si_domains_str.split(',')
                domains_list = self.server.shared_items_federated_domains
                for si_domain in si_domains_list:
                    domains_list.append(si_domain.strip())
        origin_domain = self.headers.get('Origin')
        if origin_domain != self.server.domain_full and \
           origin_domain != self.server.onion_domain and \
           origin_domain != self.server.i2p_domain and \
           origin_domain != self.server.yggdrasil_domain and \
           origin_domain in self.server.shared_items_federated_domains:
            if self.server.debug:
                print('DEBUG: ' +
                      'POST updating shared item federation ' +
                      'token for ' + origin_domain + ' to ' +
                      self.server.domain_full)
            shared_item_tokens = self.server.shared_item_federation_tokens
            shares_token = self.headers['SharesCatalog']
            self.server.shared_item_federation_tokens = \
                update_shared_item_federation_token(self.server.base_dir,
                                                    origin_domain,
                                                    shares_token,
                                                    self.server.debug,
                                                    shared_item_tokens)
        elif self.server.debug:
            fed_domains = self.server.shared_items_federated_domains
            if origin_domain not in fed_domains:
                print('origin_domain is not in federated domains list ' +
                      origin_domain)
            else:
                print('origin_domain is not a different instance. ' +
                      origin_domain + ' ' + self.server.domain_full + ' ' +
                      str(fed_domains))

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'SharesCatalog',
                        self.server.debug)

    # receive different types of post created by html_new_post
    new_post_endpoints = get_new_post_endpoints()
    for curr_post_type in new_post_endpoints:
        if not authorized:
            if self.server.debug:
                print('POST was not authorized')
            break

        post_redirect = self.server.default_timeline
        if curr_post_type == 'newshare':
            post_redirect = 'tlshares'
        elif curr_post_type == 'newwanted':
            post_redirect = 'tlwanted'

        page_number = \
            receive_new_post(self, curr_post_type, curr_path_str,
                             calling_domain, cookie,
                             self.server.content_license_url,
                             curr_session, proxy_type,
                             self.server.base_dir, self.server.debug,
                             self.server.max_post_length,
                             self.server.domain,
                             self.server.city,
                             self.server.low_bandwidth,
                             self.server.translate,
                             self.server.system_language,
                             self.server.http_prefix,
                             self.server.domain_full,
                             self.server.person_cache,
                             self.server.port,
                             self.server.auto_cw_cache,
                             self.server.recent_posts_cache,
                             self.server.allow_local_network_access,
                             self.server.yt_replace_domain,
                             self.server.twitter_replacement_domain,
                             self.server.signing_priv_key_pem,
                             self.server.show_published_date_only,
                             self.server.min_images_for_accounts,
                             self.server.peertube_instances,
                             self.server.loops_instances,
                             self.server.max_mentions,
                             self.server.max_emoji,
                             self.server.max_recent_posts,
                             self.server.cached_webfingers,
                             self.server.allow_deletion,
                             self.server.theme_name,
                             self.server.max_like_count,
                             self.server.cw_lists,
                             self.server.dogwhistles,
                             self.server.max_hashtags,
                             self.server.buy_sites,
                             self.server.project_version,
                             self.server.max_replies,
                             self.server.newswire,
                             self.server.dm_license_url,
                             self.server.block_federated,
                             self.server.onion_domain,
                             self.server.i2p_domain,
                             self.server.yggdrasil_domain,
                             self.server.max_shares_on_profile,
                             self.server.watermark_width_percent,
                             self.server.watermark_position,
                             self.server.watermark_opacity,
                             self.server.mitm_servers,
                             self.server.instance_software)
        if page_number:
            print(curr_post_type + ' post received')
            nickname = curr_path_str.split('/users/')[1]
            if '?' in nickname:
                nickname = nickname.split('?')[0]
            if '/' in nickname:
                nickname = nickname.split('/')[0]
            if ':' in nickname:
                nickname = nickname.split(':')[0]

            if calling_domain.endswith('.onion') and \
               self.server.onion_domain:
                actor_path_str = \
                    local_actor_url('http', nickname,
                                    self.server.onion_domain) + \
                    '/' + post_redirect + \
                    '?page=' + str(page_number)
                redirect_headers(self, actor_path_str, cookie,
                                 calling_domain, 303)
            elif (calling_domain.endswith('.i2p') and
                  self.server.i2p_domain):
                actor_path_str = \
                    local_actor_url('http', nickname,
                                    self.server.i2p_domain) + \
                    '/' + post_redirect + \
                    '?page=' + str(page_number)
                redirect_headers(self, actor_path_str, cookie,
                                 calling_domain, 303)
            elif (is_yggdrasil_address(calling_domain) and
                  self.server.yggdrasil_domain):
                actor_path_str = \
                    local_actor_url('http', nickname,
                                    self.server.yggdrasil_domain) + \
                    '/' + post_redirect + \
                    '?page=' + str(page_number)
                redirect_headers(self, actor_path_str, cookie,
                                 calling_domain, 303)
            else:
                actor_path_str = \
                    local_actor_url(self.server.http_prefix, nickname,
                                    self.server.domain_full) + \
                    '/' + post_redirect + '?page=' + str(page_number)
                redirect_headers(self, actor_path_str, cookie,
                                 calling_domain, 303)
            self.server.postreq_busy = False
            return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'receive post',
                        self.server.debug)

    possible_path_endings: list[str] = ('/outbox', '/wanted', '/shares')
    if string_ends_with(curr_path_str, possible_path_endings):
        if users_in_path:
            if authorized:
                self.outbox_authenticated = True
                path_users_section = curr_path_str.split('/users/')[1]
                self.post_to_nickname = path_users_section.split('/')[0]
                if ':' in self.post_to_nickname:
                    self.post_to_nickname = \
                        self.post_to_nickname.split(':')[0]
        if not self.outbox_authenticated:
            self.send_response(405)
            self.end_headers()
            self.server.postreq_busy = False
            return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'authorized',
                        self.server.debug)

    # check that the post is to an expected path
    possible_endings: list[str] = (
        '/outbox', '/inbox', '/wanted', '/shares', '/moderationaction'
    )
    if not string_ends_with(curr_path_str, possible_endings) and \
       curr_path_str != '/sharedInbox':
        print('Attempt to POST to invalid path ' + curr_path_str)
        http_400(self)
        self.server.postreq_busy = False
        return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'check path',
                        self.server.debug)

    if self.headers['Content-length'] is None or \
       self.headers['Content-type'] is None:
        http_400(self)
        self.server.postreq_busy = False
        return

    is_media_content: bool = False
    if string_starts_with(self.headers['Content-type'],
                          ('image/', 'video/', 'audio/')):
        is_media_content = True

    # check that the content length string is not too long
    if isinstance(self.headers['Content-length'], str):
        if not is_media_content:
            max_content_size = len(str(self.server.maxMessageLength))
        else:
            max_content_size = len(str(self.server.maxMediaSize))
        if len(self.headers['Content-length']) > max_content_size:
            http_400(self)
            self.server.postreq_busy = False
            return

    # read the message and convert it into a python dictionary
    length = int(self.headers['Content-length'])
    if self.server.debug:
        print('DEBUG: content-length: ' + str(length))
    if not is_media_content:
        if length > self.server.maxMessageLength:
            print('Maximum message length exceeded ' + str(length))
            http_400(self)
            self.server.postreq_busy = False
            return
    else:
        if length > self.server.maxMediaSize:
            print('Maximum media size exceeded ' + str(length))
            http_400(self)
            self.server.postreq_busy = False
            return

    # receive images to the outbox
    if self.headers['Content-type'].startswith('image/') and \
       users_in_path:
        receive_image_attachment(self, length, curr_path_str,
                                 self.server.base_dir,
                                 self.server.domain,
                                 self.server.debug,
                                 self.outbox_authenticated)
        self.server.postreq_busy = False
        return

    # refuse to receive non-json content
    content_type_str = self.headers['Content-type']
    if not string_starts_with(content_type_str,
                              ('application/json',
                               'application/activity+json',
                               'application/ld+json')):
        print("POST is not json: " + self.headers['Content-type'])
        http_code_returned: bool = False
        if self.server.debug:
            print(str(self.headers).replace('\n', ' '))
            length = int(self.headers['Content-length'])
            if length < self.server.max_post_length:
                try:
                    unknown_post = self.rfile.read(length).decode('utf-8')
                except SocketError as ex:
                    if ex.errno == errno.ECONNRESET:
                        print('EX: POST unknown_post ' +
                              'connection reset by peer')
                    else:
                        print('EX: POST unknown_post socket error')
                    self.send_response(400)
                    self.end_headers()
                    self.server.postreq_busy = False
                    return
                except ValueError as ex:
                    print('EX: POST unknown_post rfile.read failed, ' +
                          str(ex))
                    self.send_response(400)
                    self.end_headers()
                    self.server.postreq_busy = False
                    return
                print(str(unknown_post))
            else:
                http_413(self)
                http_code_returned = True
        if not http_code_returned:
            http_400(self)
        self.server.postreq_busy = False
        return

    if self.server.debug:
        print('DEBUG: Reading message')

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'check content type',
                        self.server.debug)

    # check content length before reading bytes
    if curr_path_str in ('/sharedInbox', '/inbox'):
        length: int = 0
        if self.headers.get('Content-length'):
            length = int(self.headers['Content-length'])
        elif self.headers.get('Content-Length'):
            length = int(self.headers['Content-Length'])
        elif self.headers.get('content-length'):
            length = int(self.headers['content-length'])
        if length > 10240:
            print('WARN: post to shared inbox is too long ' +
                  str(length) + ' bytes')
            http_400(self)
            self.server.postreq_busy = False
            return

    try:
        message_bytes = self.rfile.read(length)
    except SocketError as ex:
        if ex.errno == errno.ECONNRESET:
            print('WARN: POST message_bytes ' +
                  'connection reset by peer')
        else:
            print('WARN: POST message_bytes socket error')
        self.send_response(400)
        self.end_headers()
        self.server.postreq_busy = False
        return
    except ValueError as ex:
        print('EX: POST message_bytes rfile.read failed, ' + str(ex))
        self.send_response(400)
        self.end_headers()
        self.server.postreq_busy = False
        return

    # check content length after reading bytes
    if curr_path_str in ('/sharedInbox', '/inbox'):
        len_message = len(message_bytes)
        if len_message > 10240:
            print('WARN: post to shared inbox is too long ' +
                  str(len_message) + ' bytes')
            http_400(self)
            self.server.postreq_busy = False
            return

    decoded_message_bytes = message_bytes.decode("utf-8")
    if contains_invalid_chars(decoded_message_bytes):
        http_400(self)
        self.server.postreq_busy = False
        return

    if users_in_path:
        nickname = curr_path_str.split('/users/')[1]
        if '/' in nickname:
            nickname = nickname.split('/')[0]
        if ':' in nickname:
            nickname = nickname.split(':')[0]
        if nickname in self.server.block_military:
            if self.server.block_military[nickname] is True and \
               contains_military_domain(decoded_message_bytes):
                http_400(self)
                print('BLOCK: ' + nickname + ' blocked military domain')
                self.server.postreq_busy = False
                return
        if nickname in self.server.block_government:
            if self.server.block_government[nickname] is True and \
               contains_government_domain(decoded_message_bytes):
                http_400(self)
                print('BLOCK: ' + nickname + ' blocked government domain')
                self.server.postreq_busy = False
                return
        if nickname in self.server.block_bluesky:
            if self.server.block_bluesky[nickname] is True and \
               contains_bluesky_domain(decoded_message_bytes):
                http_400(self)
                print('BLOCK: ' + nickname + ' blocked bluesky domain')
                self.server.postreq_busy = False
                return
        if nickname in self.server.block_nostr:
            if self.server.block_nostr[nickname] is True and \
               contains_nostr_domain(decoded_message_bytes):
                http_400(self)
                print('BLOCK: ' + nickname + ' blocked nostr domain')
                self.server.postreq_busy = False
                return

    # convert the raw bytes to json
    try:
        message_json = json.loads(message_bytes)
    except json.decoder.JSONDecodeError as ex:
        http_400(self)
        print('EX: json decode error ' + str(ex) +
              ' from POST ' + str(message_bytes))
        self.server.postreq_busy = False
        return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'load json',
                        self.server.debug)

    # https://www.w3.org/TR/activitypub/#object-without-create
    if self.outbox_authenticated:
        if post_to_outbox(self, message_json,
                          self.server.project_version, None,
                          curr_session, proxy_type,
                          self.server.debug):
            if message_json.get('id'):
                locn_str = remove_id_ending(message_json['id'])
                self.headers['Location'] = locn_str
            self.send_response(201)
            self.end_headers()
            self.server.postreq_busy = False
            return
        if self.server.debug:
            print('Failed to post to outbox')
        self.send_response(403)
        self.end_headers()
        self.server.postreq_busy = False
        return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'post_to_outbox',
                        self.server.debug)

    # check the necessary properties are available
    if self.server.debug:
        print('DEBUG: Check message has params')

    if not message_json:
        self.send_response(403)
        self.end_headers()
        self.server.postreq_busy = False
        return

    # check that the header has a signature
    header_signature = getheader_signature_input(self.headers)

    if header_signature:
        if 'keyId=' not in header_signature:
            if self.server.debug:
                print('DEBUG: POST to inbox has no keyId in ' +
                      'header signature parameter')
            self.send_response(403)
            self.end_headers()
            self.server.postreq_busy = False
            return

    fitness_performance(postreq_start_time, self.server.fitness,
                        '_POST', 'keyId check',
                        self.server.debug)

    # handle POST containing multiple messages
    message_list: list[dict] = [message_json]
    if isinstance(message_json, list):
        message_list = message_json

    for message_list_json in message_list:
        _http_post_message_receive(self, message_list_json,
                                   postreq_start_time, users_in_path,
                                   message_bytes)

    self.server.postreq_busy = False
