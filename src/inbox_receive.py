__filename__ = "inbox_receive.py"
__author__ = "Bob Mottram"
__license__ = "AGPL3+"
__version__ = "1.7.0"
__maintainer__ = "Bob Mottram"
__email__ = "bob@libreserver.org"
__status__ = "Production"
__module_group__ = "Timeline"

import os
import time
from pprint import pprint
from src.flags import has_group_type
from src.flags import is_recent_post
from src.flags import is_quote_toot
from src.status import actor_status_expired
from src.quote import get_quote_toot_url
from src.timeFunctions import get_account_timezone
from src.utils import is_yggdrasil_address
from src.utils import valid_nickname
from src.utils import get_mutuals_of_person
from src.utils import get_actor_from_post_id
from src.utils import contains_invalid_actor_url_chars
from src.utils import get_attributed_to
from src.utils import remove_eol
from src.utils import get_protocol_prefixes
from src.utils import contains_statuses
from src.utils import delete_post
from src.utils import remove_moderation_post_from_index
from src.utils import remove_domain_port
from src.utils import get_reply_to
from src.utils import acct_handle_dir
from src.utils import has_object_string
from src.utils import has_users_path
from src.utils import has_object_string_type
from src.utils import get_config_param
from src.utils import acct_dir
from src.utils import is_dm
from src.utils import delete_cached_html
from src.utils import harmless_markup
from src.utils import has_object_dict
from src.utils import remove_post_from_cache
from src.utils import get_cached_post_filename
from src.utils import get_actor_from_post
from src.utils import locate_post
from src.utils import remove_id_ending
from src.utils import has_actor
from src.utils import text_in_file
from src.utils import is_account_dir
from src.utils import data_dir
from src.utils import get_nickname_from_actor
from src.utils import get_domain_from_actor
from src.utils import save_json
from src.utils import load_json
from src.utils import get_url_from_post
from src.utils import remove_html
from src.utils import get_full_domain
from src.utils import get_user_paths
from src.cache import remove_avatar_from_cache
from src.cache import get_person_from_cache
from src.cache import get_actor_public_key_from_id
from src.cache import store_person_in_cache
from src.cache import get_person_pub_key
from src.person import get_person_avatar_url
from src.filters import is_question_filtered
from src.question import dangerous_question
from src.question import question_update_votes
from src.posts import convert_post_content_to_html
from src.posts import download_announce
from src.posts import send_to_followers_thread
from src.posts import valid_post_content
from src.follow import send_follow_request
from src.follow import is_following_actor
from src.follow import follower_approval_active
from src.blocking import is_blocked
from src.blocking import is_blocked_domain
from src.blocking import is_blocked_nickname
from src.blocking import allowed_announce
from src.blocking import contains_military_domain
from src.blocking import contains_government_domain
from src.blocking import contains_bluesky_domain
from src.blocking import contains_nostr_domain
from src.like import update_likes_collection
from src.reaction import valid_emoji_content
from src.reaction import update_reaction_collection
from src.bookmarks import update_bookmarks_collection
from src.announce import update_announce_collection
from src.announce import is_self_announce
from src.speaker import update_speaker
from src.webapp_post import individual_post_as_html
from src.webapp_hashtagswarm import store_hash_tags
from src.data import save_string
from src.data import save_flag_file
from src.data import append_string
from src.data import prepend_string
from src.data import load_string
from src.data import erase_file
from src.data import is_a_file
from src.data import is_a_dir
from src.acceptreject import create_feature_reject
from src.acceptreject import create_feature_accept
from src.posts import send_signed_json
from src.collections import store_feature_authorization
from src.collections import allow_lists
from src.content_labels import store_person_labels


def inbox_update_index(boxname: str, base_dir: str, handle: str,
                       destination_filename: str, debug: bool) -> bool:
    """Updates the index of received posts
    The new entry is added to the top of the file
    """
    index_filename = \
        acct_handle_dir(base_dir, handle) + '/' + boxname + '.index'
    if debug:
        print('DEBUG: Updating index ' + index_filename)

    if '/' + boxname + '/' in destination_filename:
        destination_filename = \
            destination_filename.split('/' + boxname + '/')[1]

    # remove the path
    if '/' in destination_filename:
        destination_filename = destination_filename.split('/')[-1]

    written: bool = False
    if is_a_file(index_filename):
        if prepend_string(destination_filename, index_filename,
                          'EX: Failed to prepend entry to index [ex]'):
            written = True
    else:
        if save_string(destination_filename + '\n',
                       index_filename,
                       'EX: Failed to write initial entry to index [ex]'):
            written = True

    return written


def _notify_moved(base_dir: str, domain_full: str,
                  prev_actor_handle: str, new_actor_handle: str,
                  prev_actor: str, prev_avatar_image_url: str,
                  http_prefix: str) -> None:
    """Notify that an actor has moved
    """
    dir_str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for account in dirs:
            if not is_account_dir(account):
                continue
            account_dir = dir_str + '/' + account
            following_filename = account_dir + '/following.txt'
            if not is_a_file(following_filename):
                continue
            if not text_in_file(prev_actor_handle + '\n', following_filename):
                continue
            if text_in_file(new_actor_handle + '\n', following_filename):
                continue
            # notify
            moved_file = account_dir + '/.newMoved'
            if is_a_file(moved_file):
                if not text_in_file('##sent##', moved_file):
                    continue

            nickname = account.split('@')[0]
            url = \
                http_prefix + '://' + domain_full + '/users/' + nickname + \
                '?options=' + prev_actor + ';1;' + prev_avatar_image_url
            moved_str = \
                prev_actor_handle + ' ' + new_actor_handle + ' ' + url

            if is_a_file(moved_file):
                prev_moved_str = \
                    load_string(moved_file,
                                'EX: _notify_moved unable to read ' +
                                moved_file)
                if prev_moved_str:
                    if prev_moved_str == moved_str:
                        continue
            save_string(moved_str, moved_file,
                        'EX: ERROR: unable to save moved notification ' +
                        moved_file)
        break


def _person_receive_update(base_dir: str,
                           nickname: str, domain: str, port: int,
                           update_nickname: str, update_domain: str,
                           update_port: int,
                           person_json: {}, person_cache: {},
                           debug: bool, http_prefix: str,
                           session) -> bool:
    """Changes an actor. eg: avatar or display name change
    """
    url_str = get_url_from_post(person_json['url'])
    person_url = remove_html(url_str)
    if debug:
        print('Receiving actor update for ' + person_url +
              ' ' + str(person_json))
    domain_full = get_full_domain(domain, port)
    update_domain_full = get_full_domain(update_domain, update_port)
    users_paths = get_user_paths()
    users_str_found: bool = False
    for users_str in users_paths:
        actor = update_domain_full + users_str + update_nickname
        if actor in person_json['id']:
            users_str_found = True
            break
    if not users_str_found:
        actor = update_domain_full + '/' + update_nickname
        if actor in person_json['id']:
            users_str_found = True
    if not users_str_found:
        if debug:
            print('actor: ' + actor)
            print('id: ' + person_json['id'])
            print('DEBUG: Actor does not match id')
        return False
    if update_domain_full == domain_full:
        if debug:
            print('DEBUG: You can only receive actor updates ' +
                  'for domains other than your own')
        return False
    person_pub_key, _ = \
        get_actor_public_key_from_id(person_json, None)
    if not person_pub_key:
        if debug:
            print('DEBUG: actor update does not contain a public key')
        return False
    actor_filename = base_dir + '/cache/actors/' + \
        person_json['id'].replace('/', '#') + '.json'
    # check that the public keys match.
    # If they don't then this may be a nefarious attempt to hack an account
    idx = person_json['id']
    if person_cache.get(idx):
        cache_pub_key, _ = \
            get_actor_public_key_from_id(person_cache[idx]['actor'], None)
        if cache_pub_key != person_pub_key:
            if debug:
                print('WARN: Public key does not match when updating actor')
            return False
    else:
        if is_a_file(actor_filename):
            existing_person_json = load_json(actor_filename)
            if existing_person_json:
                existing_pub_key, _ = \
                    get_actor_public_key_from_id(existing_person_json, None)
                if existing_pub_key != person_pub_key:
                    if debug:
                        print('WARN: Public key does not match ' +
                              'cached actor when updating')
                    return False

    # store any labels for the person
    store_person_labels(base_dir, nickname, domain,
                        http_prefix, domain_full,
                        person_json, session)

    # save to cache in memory
    store_person_in_cache(base_dir, idx, person_json,
                          person_cache, True)
    # save to cache on file
    if save_json(person_json, actor_filename):
        if debug:
            print('actor updated for ' + idx)

    person_has_moved_url = None
    if person_json.get('movedTo'):
        if isinstance(person_json['movedTo'], str):
            person_has_moved_url = remove_html(person_json['movedTo'])
    elif person_json.get('copiedTo'):
        if isinstance(person_json['copiedTo'], str):
            person_has_moved_url = remove_html(person_json['copiedTo'])

    if person_has_moved_url:
        prev_domain_full = None
        prev_domain, prev_port = get_domain_from_actor(idx)
        if prev_domain:
            prev_domain_full = get_full_domain(prev_domain, prev_port)
        prev_nickname = get_nickname_from_actor(idx)
        new_domain = None
        new_domain, new_port = get_domain_from_actor(person_has_moved_url)
        new_domain_full = None
        if new_domain:
            new_domain_full = get_full_domain(new_domain, new_port)
        new_nickname = get_nickname_from_actor(person_has_moved_url)

        if prev_nickname and prev_domain_full and new_domain and \
           new_nickname and new_domain_full:
            new_actor = prev_nickname + '@' + prev_domain_full + ' ' + \
                new_nickname + '@' + new_domain_full
            refollow_str: str = ''
            refollow_filename = data_dir(base_dir) + '/actors_moved.txt'
            refollow_file_exists: bool = False
            if is_a_file(refollow_filename):
                refollow_str = \
                    load_string(refollow_filename,
                                'EX: _person_receive_update unable to read ' +
                                refollow_filename)
                if refollow_str is not None:
                    refollow_file_exists = True
            if new_actor not in refollow_str:
                refollow_type = 'w+'
                if refollow_file_exists:
                    refollow_type = 'a+'
                if refollow_type == 'w+':
                    save_string(new_actor + '\n', refollow_filename,
                                'EX: ' +
                                '_person_receive_update unable to write to ' +
                                refollow_filename)
                else:
                    append_string(new_actor + '\n', refollow_filename,
                                  'EX: _person_receive_update ' +
                                  'unable to write to ' + refollow_filename)
                prev_avatar_url = \
                    get_person_avatar_url(base_dir, person_json['id'],
                                          person_cache)
                if prev_avatar_url is None:
                    prev_avatar_url: str = ''
                _notify_moved(base_dir, domain_full,
                              prev_nickname + '@' + prev_domain_full,
                              new_nickname + '@' + new_domain_full,
                              person_json['id'], prev_avatar_url, http_prefix)

    # remove avatar if it exists so that it will be refreshed later
    # when a timeline is constructed
    actor_str = person_json['id'].replace('/', '-')
    remove_avatar_from_cache(base_dir, actor_str)
    return True


def _receive_update_to_question(recent_posts_cache: {}, message_json: {},
                                base_dir: str,
                                nickname: str, domain: str,
                                system_language: str,
                                allow_local_network_access: bool) -> bool:
    """Updating a question as new votes arrive
    """
    # message url of the question
    if not message_json.get('id'):
        return False
    if not has_actor(message_json, False):
        return False
    message_id = remove_id_ending(message_json['id'])
    if '#' in message_id:
        message_id = message_id.split('#', 1)[0]
    # find the question post
    post_filename = locate_post(base_dir, nickname, domain, message_id)
    if not post_filename:
        return False
    # load the json for the question
    post_json_object = load_json(post_filename)
    if not post_json_object:
        return False
    if not post_json_object.get('actor'):
        return False
    if is_question_filtered(base_dir, nickname, domain,
                            system_language, post_json_object):
        return False
    if dangerous_question(post_json_object, allow_local_network_access):
        return False
    # does the actor match?
    actor_url = get_actor_from_post(post_json_object)
    actor_url2 = get_actor_from_post(message_json)
    if actor_url != actor_url2:
        return False
    save_json(message_json, post_filename)
    # ensure that the cached post is removed if it exists, so
    # that it then will be recreated
    cached_post_filename = \
        get_cached_post_filename(base_dir, nickname, domain, message_json)
    if cached_post_filename:
        if is_a_file(cached_post_filename):
            erase_file(cached_post_filename,
                       'EX: _receive_update_to_question unable to delete ' +
                       cached_post_filename)
    # remove from memory cache
    remove_post_from_cache(message_json, recent_posts_cache)
    return True


def receive_edit_to_post(recent_posts_cache: {}, message_json: {},
                         base_dir: str,
                         nickname: str, domain: str,
                         max_mentions: int, max_emoji: int,
                         allow_local_network_access: bool,
                         debug: bool,
                         system_language: str, http_prefix: str,
                         domain_full: str, person_cache: {},
                         signing_priv_key_pem: str,
                         max_recent_posts: int, translate: {},
                         session, cached_webfingers: {}, port: int,
                         allow_deletion: bool,
                         yt_replace_domain: str,
                         twitter_replacement_domain: str,
                         show_published_date_only: bool,
                         peertube_instances: [],
                         loops_instances: [],
                         theme_name: str, max_like_count: int,
                         cw_lists: {}, dogwhistles: {},
                         min_images_for_accounts: [],
                         max_hashtags: int,
                         buy_sites: {},
                         auto_cw_cache: {},
                         onion_domain: str,
                         i2p_domain: str,
                         yggdrasil_domain: str,
                         mitm_servers: [],
                         instance_software: {},
                         block_military: {},
                         block_government: {},
                         block_bluesky: {},
                         block_nostr: {}) -> bool:
    """A post was edited
    """
    if not has_object_dict(message_json):
        return False
    if not message_json['object'].get('id'):
        return False
    if not message_json.get('actor'):
        return False
    if not has_actor(message_json, False):
        return False
    if not has_actor(message_json['object'], False):
        return False
    message_id = remove_id_ending(message_json['object']['id'])
    if '#' in message_id:
        message_id = message_id.split('#', 1)[0]
    # find the original post which was edited
    post_filename = locate_post(base_dir, nickname, domain, message_id)
    if not post_filename:
        print('EDITPOST: ' + message_id + ' has already expired')
        return False
    convert_post_content_to_html(message_json)
    harmless_markup(message_json)
    if not valid_post_content(base_dir, nickname, domain,
                              message_json, max_mentions, max_emoji,
                              allow_local_network_access, debug,
                              system_language, http_prefix,
                              domain_full, person_cache,
                              max_hashtags, onion_domain, i2p_domain,
                              yggdrasil_domain):
        print('EDITPOST: contains invalid content' + str(message_json))
        return False

    # load the json for the original post
    post_json_object = load_json(post_filename)
    if not post_json_object:
        return False
    if not post_json_object.get('actor'):
        return False
    if not has_object_dict(post_json_object):
        return False
    if 'content' not in post_json_object['object']:
        return False
    if 'content' not in message_json['object']:
        return False
    # does the actor match?
    actor_url = get_actor_from_post(post_json_object)
    actor_url2 = get_actor_from_post(message_json)
    if actor_url != actor_url2:
        print('EDITPOST: actors do not match ' +
              actor_url + ' != ' + actor_url2)
        return False
    # has the content changed?
    if post_json_object['object']['content'] == \
       message_json['object']['content']:
        # same content. Has the summary changed?
        if 'summary' in post_json_object['object'] and \
           'summary' in message_json['object']:
            if post_json_object['object']['summary'] == \
               message_json['object']['summary']:
                return False
        else:
            return False
    # save the edit history to file
    post_history_filename = post_filename.replace('.json', '') + '.edits'
    post_history_json = {}
    if is_a_file(post_history_filename):
        post_history_json = load_json(post_history_filename)
    # get the updated or published date
    if post_json_object['object'].get('updated'):
        published_str = post_json_object['object']['updated']
    else:
        published_str = post_json_object['object']['published']
    # add to the history for this date
    if not post_history_json.get(published_str):
        post_history_json[published_str] = post_json_object
        save_json(post_history_json, post_history_filename)
    # Change Update to Create
    message_json['type'] = 'Create'
    save_json(message_json, post_filename)
    # if the post has been saved both within the outbox and inbox
    # (eg. edited reminder)
    if '/outbox/' in post_filename:
        inbox_post_filename = post_filename.replace('/outbox/', '/inbox/')
        if is_a_file(inbox_post_filename):
            save_json(message_json, inbox_post_filename)
    # ensure that the cached post is removed if it exists, so
    # that it then will be recreated
    cached_post_filename = \
        get_cached_post_filename(base_dir, nickname, domain, message_json)
    if cached_post_filename:
        if is_a_file(cached_post_filename):
            erase_file(cached_post_filename,
                       'EX: _receive_edit_to_post unable to delete ' +
                       cached_post_filename)
    # remove any cached html for the post which was edited
    delete_cached_html(base_dir, nickname, domain, post_json_object)
    # remove from memory cache
    remove_post_from_cache(message_json, recent_posts_cache)
    # regenerate html for the post
    page_number: int = 1
    show_published_date_only: bool = False
    show_individual_post_icons: bool = True
    manually_approve_followers = \
        follower_approval_active(base_dir, nickname, domain)
    not_dm = not is_dm(message_json)
    timezone = get_account_timezone(base_dir, nickname, domain)
    mitm: bool = False
    if is_a_file(post_filename.replace('.json', '') + '.mitm'):
        mitm = True
    bold_reading: bool = False
    bold_reading_filename = \
        acct_dir(base_dir, nickname, domain) + '/.boldReading'
    if is_a_file(bold_reading_filename):
        bold_reading = True
    timezone = get_account_timezone(base_dir, nickname, domain)
    lists_enabled = get_config_param(base_dir, "listsEnabled")
    minimize_all_images: bool = False
    if nickname in min_images_for_accounts:
        minimize_all_images = True
    # get the list of mutuals for the current account
    mutuals_list: list[str] = \
        get_mutuals_of_person(base_dir, nickname, domain)
    individual_post_as_html(signing_priv_key_pem, False,
                            recent_posts_cache, max_recent_posts,
                            translate, page_number, base_dir,
                            session, cached_webfingers, person_cache,
                            nickname, domain, port, message_json,
                            None, True, allow_deletion,
                            http_prefix, __version__, 'inbox',
                            yt_replace_domain,
                            twitter_replacement_domain,
                            show_published_date_only,
                            peertube_instances,
                            loops_instances,
                            allow_local_network_access,
                            theme_name, system_language,
                            max_like_count, not_dm,
                            show_individual_post_icons,
                            manually_approve_followers,
                            False, True, False, cw_lists,
                            lists_enabled, timezone, mitm,
                            bold_reading, dogwhistles,
                            minimize_all_images, None,
                            buy_sites, auto_cw_cache,
                            mitm_servers, instance_software,
                            mutuals_list,
                            block_military,
                            block_government,
                            block_bluesky,
                            block_nostr)
    return True


def receive_move_activity(session, base_dir: str,
                          http_prefix: str, domain: str, port: int,
                          cached_webfingers: {},
                          person_cache: {}, message_json: {},
                          nickname: str, debug: bool,
                          signing_priv_key_pem: str,
                          send_threads: [],
                          post_log: [],
                          federation_list: [],
                          onion_domain: str,
                          i2p_domain: str,
                          yggdrasil_domain: str,
                          sites_unavailable: [],
                          blocked_cache: [],
                          block_federated: [],
                          system_language: str,
                          mitm_servers: []) -> bool:
    """Receives a move activity within the POST section of HTTPServer
    https://codeberg.org/fediverse/fep/src/branch/main/fep/7628/fep-7628.md
    """
    if message_json['type'] != 'Move':
        return False
    if not has_actor(message_json, debug):
        if debug:
            print('INBOX: Move activity has no actor: ' + str(message_json))
        return False
    if not message_json.get('object'):
        if debug:
            print('INBOX: Move activity object not found: ' +
                  str(message_json))
        return False
    if not isinstance(message_json['object'], str):
        if debug:
            print('INBOX: Move activity object is not a string: ' +
                  str(message_json))
        return False
    if not message_json.get('target'):
        if debug:
            print('INBOX: Move activity has no target')
        return False
    if not isinstance(message_json['target'], str):
        if debug:
            print('INBOX: Move activity target is not a string: ' +
                  str(message_json['target']))
        return False
    previous_actor = None
    actor_url = get_actor_from_post(message_json)
    if message_json['object'] == actor_url:
        print('INBOX: Move activity sent by old actor ' +
              actor_url + ' moving to ' + message_json['target'])
        previous_actor = actor_url
    elif message_json['target'] == actor_url:
        print('INBOX: Move activity sent by new actor ' +
              actor_url + ' moving from ' +
              message_json['object'])
        previous_actor = message_json['object']
    if not previous_actor:
        print('INBOX: Move activity previous actor not found: ' +
              str(message_json))
    moved_actor = message_json['target']
    # are we following the previous actor?
    if not is_following_actor(base_dir, nickname, domain, previous_actor):
        print('INBOX: Move activity not following previous actor: ' +
              nickname + ' ' + previous_actor)
        return False
    # are we already following the moved actor?
    if is_following_actor(base_dir, nickname, domain, moved_actor):
        print('INBOX: Move activity not following previous actor: ' +
              nickname + ' ' + moved_actor)
        return False
    # follow the moved actor
    moved_nickname = get_nickname_from_actor(moved_actor)
    if not moved_nickname:
        print('INBOX: Move activity invalid actor: ' + moved_actor)
        return False
    moved_domain, moved_port = get_domain_from_actor(moved_actor)
    if not moved_domain:
        print('INBOX: Move activity invalid domain: ' + moved_actor)
        return False
    # is the moved actor blocked?
    if is_blocked(base_dir, nickname, domain,
                  moved_nickname, moved_domain,
                  blocked_cache, block_federated):
        print('INBOX: Move activity actor is blocked: ' + moved_actor)
        return False
    print('INBOX: Move activity sending follow request: ' +
          nickname + ' ' + moved_actor)
    send_follow_request(session,
                        base_dir, nickname,
                        domain, domain, port,
                        http_prefix,
                        moved_nickname,
                        moved_domain,
                        moved_actor,
                        moved_port, http_prefix,
                        False, federation_list,
                        send_threads,
                        post_log,
                        cached_webfingers,
                        person_cache, debug,
                        __version__,
                        signing_priv_key_pem,
                        domain,
                        onion_domain,
                        i2p_domain,
                        yggdrasil_domain,
                        sites_unavailable,
                        system_language,
                        mitm_servers)
    return True


def receive_update_activity(recent_posts_cache: {}, session, base_dir: str,
                            http_prefix: str, domain: str, port: int,
                            cached_webfingers: {},
                            person_cache: {}, message_json: {},
                            nickname: str, debug: bool,
                            max_mentions: int, max_emoji: int,
                            allow_local_network_access: bool,
                            system_language: str,
                            signing_priv_key_pem: str,
                            max_recent_posts: int, translate: {},
                            allow_deletion: bool,
                            yt_replace_domain: str,
                            twitter_replacement_domain: str,
                            show_published_date_only: bool,
                            peertube_instances: [],
                            loops_instances: [],
                            theme_name: str, max_like_count: int,
                            cw_lists: {}, dogwhistles: {},
                            min_images_for_accounts: [],
                            max_hashtags: int,
                            buy_sites: {},
                            auto_cw_cache: {},
                            onion_domain: str,
                            i2p_domain: str,
                            yggdrasil_domain: str,
                            mitm_servers: [],
                            instance_software: {},
                            block_military: {},
                            block_government: {},
                            block_bluesky: {},
                            block_nostr: {}) -> bool:
    """Receives an Update activity within the POST section of HTTPServer
    """
    if message_json['type'] != 'Update':
        return False
    if not has_actor(message_json, debug):
        return False
    if not has_object_string_type(message_json, debug):
        return False
    actor_url = get_actor_from_post(message_json)
    if not has_users_path(actor_url):
        if debug:
            print('DEBUG: "users" or "profile" missing from actor in ' +
                  message_json['type'])
        return False

    if message_json['object']['type'] == 'Question':
        if _receive_update_to_question(recent_posts_cache, message_json,
                                       base_dir, nickname, domain,
                                       system_language,
                                       allow_local_network_access):
            if debug:
                print('DEBUG: Question update was received')
            return True
    elif message_json['object']['type'] in ('Note', 'Event'):
        if message_json['object'].get('id'):
            domain_full = get_full_domain(domain, port)
            if receive_edit_to_post(recent_posts_cache, message_json,
                                    base_dir, nickname, domain,
                                    max_mentions, max_emoji,
                                    allow_local_network_access,
                                    debug, system_language, http_prefix,
                                    domain_full, person_cache,
                                    signing_priv_key_pem,
                                    max_recent_posts, translate,
                                    session, cached_webfingers, port,
                                    allow_deletion,
                                    yt_replace_domain,
                                    twitter_replacement_domain,
                                    show_published_date_only,
                                    peertube_instances,
                                    loops_instances,
                                    theme_name, max_like_count,
                                    cw_lists, dogwhistles,
                                    min_images_for_accounts,
                                    max_hashtags, buy_sites,
                                    auto_cw_cache,
                                    onion_domain, i2p_domain,
                                    yggdrasil_domain,
                                    mitm_servers,
                                    instance_software,
                                    block_military,
                                    block_government,
                                    block_bluesky,
                                    block_nostr):
                print('EDITPOST: received ' + message_json['object']['id'])
                return True
        else:
            print('EDITPOST: rejected ' + str(message_json))
            return False

    if message_json['object']['type'] == 'Person' or \
       message_json['object']['type'] == 'Application' or \
       message_json['object']['type'] == 'Group' or \
       message_json['object']['type'] == 'Service':
        if message_json['object'].get('url') and \
           message_json['object'].get('id'):
            if debug:
                print('Request to update actor: ' + str(message_json))
            actor_url = get_actor_from_post(message_json)
            update_nickname = get_nickname_from_actor(actor_url)
            update_domain, update_port = \
                get_domain_from_actor(actor_url)
            if update_nickname and update_domain:
                if _person_receive_update(base_dir,
                                          nickname, domain, port,
                                          update_nickname, update_domain,
                                          update_port,
                                          message_json['object'],
                                          person_cache, debug, http_prefix,
                                          session):
                    print('Person Update: ' + str(message_json))
                    if debug:
                        print('DEBUG: Profile update was received for ' +
                              str(message_json['object']['url']))
                        return True
    return False


def _already_liked(base_dir: str, nickname: str, domain: str,
                   post_url: str, liker_actor: str) -> bool:
    """Is the given post already liked by the given handle?
    """
    post_filename = \
        locate_post(base_dir, nickname, domain, post_url)
    if not post_filename:
        return False
    post_json_object = load_json(post_filename)
    if not post_json_object:
        return False
    if not has_object_dict(post_json_object):
        return False
    if not post_json_object['object'].get('likes'):
        return False
    if not post_json_object['object']['likes'].get('items'):
        return False
    for like in post_json_object['object']['likes']['items']:
        if not like.get('type'):
            continue
        if not like.get('actor'):
            continue
        if like['type'] != 'Like':
            continue
        if like['actor'] == liker_actor:
            return True
    return False


def _already_reacted(base_dir: str, nickname: str, domain: str,
                     post_url: str, reaction_actor: str,
                     emoji_content: str) -> bool:
    """Is the given post already emoji reacted by the given handle?
    """
    post_filename = \
        locate_post(base_dir, nickname, domain, post_url)
    if not post_filename:
        return False
    post_json_object = load_json(post_filename)
    if not post_json_object:
        return False
    if not has_object_dict(post_json_object):
        return False
    if not post_json_object['object'].get('reactions'):
        return False
    if not post_json_object['object']['reactions'].get('items'):
        return False
    for react in post_json_object['object']['reactions']['items']:
        if not react.get('type'):
            continue
        if not react.get('content'):
            continue
        if not react.get('actor'):
            continue
        if react['type'] != 'EmojiReact':
            continue
        if react['content'] != emoji_content:
            continue
        if react['actor'] == reaction_actor:
            return True
    return False


def _like_notify(base_dir: str, domain: str,
                 onion_domain: str, i2p_domain: str,
                 yggdrasil_domain: str,
                 handle: str, actor: str, url: str) -> None:
    """Creates a notification that a like has arrived
    """
    # This is not you liking your own post
    if actor in url:
        return

    # check that the liked post was by this handle
    nickname = handle.split('@')[0]
    if '/' + domain + '/users/' + nickname not in url:
        if onion_domain:
            if '/' + onion_domain + '/users/' + nickname not in url:
                return
        if i2p_domain:
            if '/' + i2p_domain + '/users/' + nickname not in url:
                return
        if yggdrasil_domain:
            if '/' + yggdrasil_domain + '/users/' + nickname not in url:
                return
        if not i2p_domain and not onion_domain and not yggdrasil_domain:
            return

    account_dir = acct_handle_dir(base_dir,  handle)

    # are like notifications enabled?
    notify_likes_enabled_filename = account_dir + '/.notifyLikes'
    if not is_a_file(notify_likes_enabled_filename):
        return

    like_file = account_dir + '/.newLike'
    if is_a_file(like_file):
        if not text_in_file('##sent##', like_file):
            return

    liker_nickname = get_nickname_from_actor(actor)
    liker_domain, _ = get_domain_from_actor(actor)
    if liker_nickname and liker_domain:
        liker_handle = liker_nickname + '@' + liker_domain
    else:
        print('_like_notify liker_handle: ' +
              str(liker_nickname) + '@' + str(liker_domain))
        liker_handle = actor
    if liker_handle == handle:
        return

    like_str = liker_handle + ' ' + url + '?likedBy=' + actor
    prev_like_file = account_dir + '/.prevLike'
    # was there a previous like notification?
    if is_a_file(prev_like_file):
        # is it the same as the current notification ?
        prev_like_str = \
            load_string(prev_like_file,
                        'EX: _like_notify unable to read ' + prev_like_file)
        if prev_like_str:
            if prev_like_str == like_str:
                return
    save_string(like_str, prev_like_file,
                'EX: ERROR: unable to save previous like notification ' +
                prev_like_file)
    save_string(like_str, like_file,
                'EX: ERROR: unable to write like notification file ' +
                like_file)


def _reaction_notify(base_dir: str, domain: str, onion_domain: str,
                     handle: str, actor: str,
                     url: str, emoji_content: str) -> None:
    """Creates a notification that an emoji reaction has arrived
    """
    # This is not you reacting to your own post
    if actor in url:
        return

    # check that the reaction post was by this handle
    nickname = handle.split('@')[0]
    if '/' + domain + '/users/' + nickname not in url:
        if not onion_domain:
            return
        if '/' + onion_domain + '/users/' + nickname not in url:
            return

    account_dir = acct_handle_dir(base_dir, handle)

    # are reaction notifications enabled?
    notify_reaction_enabled_filename = account_dir + '/.notifyReactions'
    if not is_a_file(notify_reaction_enabled_filename):
        return

    reaction_file = account_dir + '/.newReaction'
    if is_a_file(reaction_file):
        if not text_in_file('##sent##', reaction_file):
            return

    reaction_nickname = get_nickname_from_actor(actor)
    reaction_domain, _ = get_domain_from_actor(actor)
    if reaction_nickname and reaction_domain:
        reaction_handle = reaction_nickname + '@' + reaction_domain
    else:
        print('_reaction_notify reaction_handle: ' +
              str(reaction_nickname) + '@' + str(reaction_domain))
        reaction_handle = actor
    if reaction_handle == handle:
        return
    reaction_str = \
        reaction_handle + ' ' + url + '?reactBy=' + actor + \
        ';emoj=' + emoji_content
    prev_reaction_file = account_dir + '/.prevReaction'
    # was there a previous reaction notification?
    if is_a_file(prev_reaction_file):
        # is it the same as the current notification ?
        prev_reaction_str = \
            load_string(prev_reaction_file,
                        'EX: _reaction_notify unable to read ' +
                        prev_reaction_file)
        if prev_reaction_str is not None:
            if prev_reaction_str == reaction_str:
                return
    save_string(reaction_str, prev_reaction_file,
                'EX: ERROR: unable to save previous reaction notification ' +
                prev_reaction_file)
    save_string(reaction_str, reaction_file,
                'EX: ERROR: unable to write reaction notification file ' +
                reaction_file)


def receive_like(recent_posts_cache: {},
                 session, handle: str, base_dir: str,
                 http_prefix: str, domain: str, port: int,
                 onion_domain: str, i2p_domain: str,
                 yggdrasil_domain: str,
                 cached_webfingers: {},
                 person_cache: {}, message_json: {},
                 debug: bool,
                 signing_priv_key_pem: str,
                 max_recent_posts: int, translate: {},
                 allow_deletion: bool,
                 yt_replace_domain: str,
                 twitter_replacement_domain: str,
                 peertube_instances: [],
                 loops_instances: [],
                 allow_local_network_access: bool,
                 theme_name: str, system_language: str,
                 max_like_count: int, cw_lists: {},
                 lists_enabled: str,
                 bold_reading: bool, dogwhistles: {},
                 min_images_for_accounts: [],
                 buy_sites: {},
                 auto_cw_cache: {},
                 mitm_servers: [],
                 instance_software: {},
                 block_military: {},
                 block_government: {},
                 block_bluesky: {},
                 block_nostr: {}) -> bool:
    """Receives a Like activity within the POST section of HTTPServer
    """
    if message_json['type'] != 'Like':
        return False
    if not has_actor(message_json, debug):
        return False
    if not has_object_string(message_json, debug):
        return False
    if not message_json.get('to'):
        if debug:
            print('DEBUG: ' + message_json['type'] + ' has no "to" list')
        return False
    actor_url = get_actor_from_post(message_json)
    if not has_users_path(actor_url):
        if debug:
            print('DEBUG: "users" or "profile" missing from actor in ' +
                  message_json['type'])
        return False
    if '/statuses/' not in message_json['object']:
        if debug:
            print('DEBUG: "statuses" missing from object in ' +
                  message_json['type'])
        return False
    handle_dir = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        print('DEBUG: unknown recipient of like - ' + handle)
    # if this post in the outbox of the person?
    handle_name = handle.split('@')[0]
    handle_dom = handle.split('@')[1]
    post_liked_id = message_json['object']
    post_filename = \
        locate_post(base_dir, handle_name, handle_dom, post_liked_id)
    if not post_filename:
        if debug:
            print('DEBUG: post not found in inbox or outbox')
            print(post_liked_id)
        return True
    if debug:
        print('DEBUG: liked post found in inbox')

    like_actor = get_actor_from_post(message_json)
    handle_name = handle.split('@')[0]
    handle_dom = handle.split('@')[1]
    if not _already_liked(base_dir,
                          handle_name, handle_dom,
                          post_liked_id,
                          like_actor):
        _like_notify(base_dir, domain, onion_domain, i2p_domain,
                     yggdrasil_domain, handle,
                     like_actor, post_liked_id)
    update_likes_collection(recent_posts_cache, base_dir, post_filename,
                            post_liked_id, like_actor,
                            handle_name, domain, debug, None)
    # regenerate the html
    liked_post_json = load_json(post_filename)
    if liked_post_json:
        if liked_post_json.get('type'):
            if liked_post_json['type'] == 'Announce' and \
               liked_post_json.get('object'):
                if isinstance(liked_post_json['object'], str):
                    announce_like_url = liked_post_json['object']
                    announce_liked_filename = \
                        locate_post(base_dir, handle_name,
                                    domain, announce_like_url)
                    if announce_liked_filename:
                        post_liked_id = announce_like_url
                        post_filename = announce_liked_filename
                        update_likes_collection(recent_posts_cache,
                                                base_dir,
                                                post_filename,
                                                post_liked_id,
                                                like_actor,
                                                handle_name,
                                                domain, debug, None)
        if liked_post_json:
            if debug:
                cached_post_filename = \
                    get_cached_post_filename(base_dir, handle_name, domain,
                                             liked_post_json)
                print('Liked post json: ' + str(liked_post_json))
                print('Liked post nickname: ' + handle_name + ' ' + domain)
                print('Liked post cache: ' + str(cached_post_filename))
            page_number: int = 1
            show_published_date_only: bool = False
            show_individual_post_icons: bool = True
            manually_approve_followers = \
                follower_approval_active(base_dir, handle_name, domain)
            not_dm = not is_dm(liked_post_json)
            timezone = get_account_timezone(base_dir, handle_name, domain)
            mitm: bool = False
            test_filename = post_filename.replace('.json', '') + '.mitm'
            if is_a_file(test_filename):
                mitm = True
            minimize_all_images: bool = False
            if handle_name in min_images_for_accounts:
                minimize_all_images = True
            # get the list of mutuals for the current account
            mutuals_list: list[str] = \
                get_mutuals_of_person(base_dir, handle_name, domain)
            individual_post_as_html(signing_priv_key_pem, False,
                                    recent_posts_cache, max_recent_posts,
                                    translate, page_number, base_dir,
                                    session, cached_webfingers, person_cache,
                                    handle_name, domain, port, liked_post_json,
                                    None, True, allow_deletion,
                                    http_prefix, __version__,
                                    'inbox',
                                    yt_replace_domain,
                                    twitter_replacement_domain,
                                    show_published_date_only,
                                    peertube_instances,
                                    loops_instances,
                                    allow_local_network_access,
                                    theme_name, system_language,
                                    max_like_count, not_dm,
                                    show_individual_post_icons,
                                    manually_approve_followers,
                                    False, True, False, cw_lists,
                                    lists_enabled, timezone, mitm,
                                    bold_reading, dogwhistles,
                                    minimize_all_images, None, buy_sites,
                                    auto_cw_cache, mitm_servers,
                                    instance_software, mutuals_list,
                                    block_military,
                                    block_government,
                                    block_bluesky,
                                    block_nostr)
    return True


def receive_feature_request(session,
                            session_onion, session_i2p, session_yggdrasil,
                            handle: str, base_dir: str,
                            http_prefix: str, domain: str, port: int,
                            onion_domain: str, i2p_domain: str,
                            yggdrasil_domain: str,
                            cached_webfingers: {},
                            person_cache: {}, message_json: {},
                            debug: bool,
                            signing_priv_key_pem: str,
                            system_language: str,
                            mitm_servers: [],
                            blocked_cache: [],
                            block_federated: [],
                            federation_list: [],
                            send_threads: [], post_log: [],
                            sites_unavailable: []) -> bool:
    """Receives a FeatureRequest activity within the POST section of HTTPServer
    https://codeberg.org/fediverse/fep/src/branch/main/fep/7aa9/fep-7aa9.md
    """
    if message_json['type'] != 'FeatureRequest':
        return False
    if not has_object_string(message_json, debug):
        return False
    if not message_json.get('id'):
        return False
    if not isinstance(message_json['id'], str):
        return False
    if not message_json.get('instrument'):
        return False
    if not isinstance(message_json['instrument'], str):
        return False
    actor_url = message_json['object']
    actor_nickname = get_nickname_from_actor(actor_url)
    if not actor_nickname:
        if debug:
            print('DEBUG: FeatureRequest has no actor nickname ' + actor_url)
        return False
    if '/' + actor_nickname + '/' in actor_url:
        actor_url = \
            actor_url.split('/' + actor_nickname + '/')[0] + \
            '/' + actor_nickname
    actor_domain, actor_port = get_domain_from_actor(actor_url)
    if not actor_domain:
        if debug:
            print('DEBUG: FeatureRequest has no actor domain ' + actor_url)
        return False
    actor_domain_full = get_full_domain(actor_domain, actor_port)
    handle2 = actor_nickname + '@' + actor_domain_full
    handle2_dir = acct_handle_dir(base_dir, handle2)
    if not is_a_dir(handle2_dir):
        print('DEBUG: unknown recipient of FeatureRequest - ' + handle2)
        return True

    sender_url = message_json['id']
    sender_nickname = get_nickname_from_actor(sender_url)
    if not sender_nickname:
        if debug:
            print('DEBUG: FeatureRequest has no sender nickname ' + sender_url)
        return False
    if '/' + sender_nickname + '/' in sender_url:
        sender_url = \
            sender_url.split('/' + sender_nickname + '/')[0] + \
            '/' + sender_nickname
    sender_domain, sender_port = get_domain_from_actor(sender_url)
    if not sender_domain:
        if debug:
            print('DEBUG: FeatureRequest has no sender domain ' + sender_url)
        return False
    sender_domain_full = get_full_domain(sender_domain, sender_port)
    sender_handle = sender_nickname + '@' + sender_domain_full
    if is_blocked(base_dir, actor_nickname, actor_domain_full,
                  sender_nickname, sender_domain_full,
                  blocked_cache, block_federated):
        print('BLOCK: FeatureRequest sender actor is blocked ' +
              sender_handle + ' by ' + actor_url)
        return False

    handle_nickname = handle.split('@')[0]
    mutuals: list[str] = \
        get_mutuals_of_person(base_dir, handle_nickname, domain)

    new_featured_item = None
    if allow_lists(base_dir, handle_nickname, domain) and \
       sender_handle + '\n' in mutuals:
        acceptreject_json, new_featured_item = \
            create_feature_accept(federation_list,
                                  actor_nickname, actor_domain, actor_port,
                                  sender_url, '', http_prefix, message_json)
        if debug:
            pprint(acceptreject_json)
            print('ACCEPT: sending FeatureRequest Accept from ' +
                  actor_nickname + '@' + actor_domain_full +
                  ' to ' + sender_nickname + '@' + sender_domain_full)
    else:
        acceptreject_json = \
            create_feature_reject(federation_list,
                                  actor_nickname, actor_domain, actor_port,
                                  sender_url, '', http_prefix, message_json)
        if debug:
            pprint(acceptreject_json)
            print('REJECT: sending FeatureRequest Reject from ' +
                  actor_nickname + '@' + actor_domain_full +
                  ' to ' + sender_nickname + '@' + sender_domain_full)

    curr_session = session
    curr_domain = domain
    curr_port = port
    curr_http_prefix = http_prefix
    if onion_domain and \
       not curr_domain.endswith('.onion') and \
       sender_domain.endswith('.onion'):
        curr_session = session_onion
        curr_http_prefix: str = 'http'
        curr_domain = onion_domain
        curr_port = 80
        port = 80
        if debug:
            print('Domain switched from ' + domain +
                  ' to ' + curr_domain)
    elif (i2p_domain and
          not curr_domain.endswith('.i2p') and
          sender_domain.endswith('.i2p')):
        curr_session = session_i2p
        curr_http_prefix: str = 'http'
        curr_domain = i2p_domain
        curr_port = 80
        port = 80
        if debug:
            print('Domain switched from ' + domain +
                  ' to ' + curr_domain)
    elif (yggdrasil_domain and
          not is_yggdrasil_address(curr_domain) and
          is_yggdrasil_address(sender_domain)):
        curr_session = session_yggdrasil
        curr_http_prefix: str = 'http'
        curr_domain = yggdrasil_domain
        curr_port = 80
        port = 80
        if debug:
            print('Domain switched from ' + domain +
                  ' to ' + curr_domain)

    extra_headers: dict = {}
    client_to_server: bool = False
    group_account: bool = False
    if has_group_type(base_dir, actor_url, person_cache):
        group_account = True
    if send_signed_json(acceptreject_json, curr_session, base_dir,
                        sender_nickname, sender_domain, sender_port,
                        actor_nickname, domain, curr_port,
                        curr_http_prefix, client_to_server,
                        federation_list,
                        send_threads, post_log, cached_webfingers,
                        person_cache, debug, __version__, None,
                        group_account, signing_priv_key_pem,
                        326735214, curr_domain,
                        onion_domain, i2p_domain, yggdrasil_domain,
                        extra_headers, sites_unavailable,
                        system_language, mitm_servers) == 0:
        if new_featured_item:
            store_feature_authorization(base_dir,
                                        handle_nickname, domain,
                                        new_featured_item)
    return True


def receive_actor_status(base_dir: str, person_cache: {}, message_json: {},
                         debug: bool) -> bool:
    """Receives an sm:ActorStatus activity within the POST section
    of HTTPServer
    https://codeberg.org/fediverse/fep/src/branch/main/fep/82f6/fep-82f6.md
    """
    if message_json['type'] not in ('sm:ActorStatus', 'ActorStatus'):
        return False
    if 'id' not in message_json:
        print('DEBUG: receive_actor_status no id ' + str(message_json))
        return True
    if not message_json.get('published'):
        print('DEBUG: receive_actor_status no published ' + str(message_json))
        return True
    if 'content' not in message_json:
        print('DEBUG: receive_actor_status no content ' + str(message_json))
        return True
    if not isinstance(message_json['published'], str):
        print('DEBUG: receive_actor_status published not string ' +
              str(message_json))
        return True
    if not isinstance(message_json['content'], str):
        print('DEBUG: receive_actor_status content not string ' +
              str(message_json))
        return True
    if len(message_json['content']) > 100:
        print('DEBUG: receive_actor_status content too long ' +
              str(len(message_json['content'])))
        return True
    actor_url = None
    # use attributedTo if available
    if message_json.get('attributedTo'):
        actor_url = get_attributed_to(message_json['attributedTo'])
    if not actor_url:
        # if not then try to find the actor
        if has_actor(message_json, debug):
            actor_url = get_actor_from_post(message_json)
    if not actor_url:
        print('DEBUG: receive_actor_status no actor url ' +
              str(message_json))
        return True
    if not has_users_path(actor_url):
        if debug:
            print('DEBUG: "users" or "profile" missing from actor status in ' +
                  str(message_json))
        return True
    actor_json = get_person_from_cache(base_dir, actor_url, person_cache)
    if not actor_json:
        print('DEBUG: receive_actor_status actor not found ' + actor_url)
        return True
    if actor_status_expired(message_json):
        print('DEBUG: receive_actor_status expired ' + str(message_json))
        return True
    actor_json['sm:status'] = message_json
    allow_write_to_file = True
    store_person_in_cache(base_dir, actor_url,
                          actor_json, person_cache,
                          allow_write_to_file)
    return True


def receive_reaction(recent_posts_cache: {},
                     session, handle: str, base_dir: str,
                     http_prefix: str, domain: str, port: int,
                     onion_domain: str,
                     cached_webfingers: {},
                     person_cache: {}, message_json: {},
                     debug: bool,
                     signing_priv_key_pem: str,
                     max_recent_posts: int, translate: {},
                     allow_deletion: bool,
                     yt_replace_domain: str,
                     twitter_replacement_domain: str,
                     peertube_instances: [],
                     loops_instances: [],
                     allow_local_network_access: bool,
                     theme_name: str, system_language: str,
                     max_like_count: int, cw_lists: {},
                     lists_enabled: str, bold_reading: bool,
                     dogwhistles: {},
                     min_images_for_accounts: [],
                     buy_sites: {},
                     auto_cw_cache: {},
                     mitm_servers: [],
                     instance_software: {},
                     blocked_cache: [],
                     block_federated: [],
                     block_military: {},
                     block_government: {},
                     block_bluesky: {},
                     block_nostr: {}) -> bool:
    """Receives an emoji reaction within the POST section of HTTPServer
    """
    if message_json['type'] != 'EmojiReact':
        return False
    if not has_actor(message_json, debug):
        return False
    if not has_object_string(message_json, debug):
        return False
    if 'content' not in message_json:
        if debug:
            print('DEBUG: ' + message_json['type'] + ' has no "content"')
        return False
    if not isinstance(message_json['content'], str):
        if debug:
            print('DEBUG: ' + message_json['type'] + ' content is not string')
        return False
    actor_url = get_actor_from_post(message_json)
    if not valid_emoji_content(message_json['content']):
        print('_receive_reaction: Invalid emoji reaction: "' +
              message_json['content'] + '" from ' + actor_url)
        return False
    if not has_users_path(actor_url):
        if debug:
            print('DEBUG: "users" or "profile" missing from actor in ' +
                  message_json['type'])
        return False
    if '/statuses/' not in message_json['object']:
        if debug:
            print('DEBUG: "statuses" missing from object in ' +
                  message_json['type'])
        return False
    handle_dir = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        print('DEBUG: unknown recipient of emoji reaction - ' + handle)
    if is_a_file(handle_dir + '/.hideReactionButton'):
        print('Emoji reaction rejected by ' + handle +
              ' due to their settings')
        return True
    # if this post in the outbox of the person?
    handle_name = handle.split('@')[0]
    handle_dom = handle.split('@')[1]

    post_reaction_id = message_json['object']
    emoji_content = remove_html(message_json['content'])
    if not emoji_content:
        if debug:
            print('DEBUG: emoji reaction has no content')
        return True
    post_filename = locate_post(base_dir, handle_name, handle_dom,
                                post_reaction_id)
    if not post_filename:
        if debug:
            print('DEBUG: emoji reaction post not found in inbox or outbox')
            print(post_reaction_id)
        return True
    if debug:
        print('DEBUG: emoji reaction post found in inbox')

    reaction_actor = get_actor_from_post(message_json)
    # is the reaction actor blocked?
    reaction_actor_nickname = get_nickname_from_actor(reaction_actor)
    reaction_actor_domain, _ = get_domain_from_actor(reaction_actor)
    if not reaction_actor_nickname or \
       not reaction_actor_domain:
        print("DEBUG: no reaction actor " + str(reaction_actor))
        return True
    if is_blocked(base_dir, handle_name, handle_dom,
                  reaction_actor_nickname, reaction_actor_domain,
                  blocked_cache, block_federated):
        if debug:
            print('BLOCK: reaction from ' +
                  reaction_actor_nickname + '@' + reaction_actor_domain +
                  ' blocked')
        return True

    if not _already_reacted(base_dir,
                            handle_name, handle_dom,
                            post_reaction_id,
                            reaction_actor,
                            emoji_content):
        _reaction_notify(base_dir, domain, onion_domain, handle,
                         reaction_actor, post_reaction_id, emoji_content)
    update_reaction_collection(recent_posts_cache, base_dir, post_filename,
                               post_reaction_id, reaction_actor,
                               handle_name, domain, debug, None, emoji_content)
    # regenerate the html
    reaction_post_json = load_json(post_filename)
    if reaction_post_json:
        if reaction_post_json.get('type'):
            if reaction_post_json['type'] == 'Announce' and \
               reaction_post_json.get('object'):
                if isinstance(reaction_post_json['object'], str):
                    announce_reaction_url = reaction_post_json['object']
                    announce_reaction_filename = \
                        locate_post(base_dir, handle_name,
                                    domain, announce_reaction_url)
                    if announce_reaction_filename:
                        post_reaction_id = announce_reaction_url
                        post_filename = announce_reaction_filename
                        update_reaction_collection(recent_posts_cache,
                                                   base_dir,
                                                   post_filename,
                                                   post_reaction_id,
                                                   reaction_actor,
                                                   handle_name,
                                                   domain, debug, None,
                                                   emoji_content)
        if reaction_post_json:
            if debug:
                cached_post_filename = \
                    get_cached_post_filename(base_dir, handle_name, domain,
                                             reaction_post_json)
                print('Reaction post json: ' + str(reaction_post_json))
                print('Reaction post nickname: ' + handle_name + ' ' + domain)
                print('Reaction post cache: ' + str(cached_post_filename))
            page_number: int = 1
            show_published_date_only: bool = False
            show_individual_post_icons: bool = True
            manually_approve_followers = \
                follower_approval_active(base_dir, handle_name, domain)
            not_dm = not is_dm(reaction_post_json)
            timezone = get_account_timezone(base_dir, handle_name, domain)
            mitm: bool = False
            test_filename = post_filename.replace('.json', '') + '.mitm'
            if is_a_file(test_filename):
                mitm = True
            minimize_all_images: bool = False
            if handle_name in min_images_for_accounts:
                minimize_all_images = True
            # get the list of mutuals for the current account
            mutuals_list: list[str] = \
                get_mutuals_of_person(base_dir, handle_name, domain)
            individual_post_as_html(signing_priv_key_pem, False,
                                    recent_posts_cache, max_recent_posts,
                                    translate, page_number, base_dir,
                                    session, cached_webfingers, person_cache,
                                    handle_name, domain, port,
                                    reaction_post_json,
                                    None, True, allow_deletion,
                                    http_prefix, __version__,
                                    'inbox',
                                    yt_replace_domain,
                                    twitter_replacement_domain,
                                    show_published_date_only,
                                    peertube_instances,
                                    loops_instances,
                                    allow_local_network_access,
                                    theme_name, system_language,
                                    max_like_count, not_dm,
                                    show_individual_post_icons,
                                    manually_approve_followers,
                                    False, True, False, cw_lists,
                                    lists_enabled, timezone, mitm,
                                    bold_reading, dogwhistles,
                                    minimize_all_images, None, buy_sites,
                                    auto_cw_cache, mitm_servers,
                                    instance_software, mutuals_list,
                                    block_military,
                                    block_government,
                                    block_bluesky,
                                    block_nostr)
    return True


def receive_zot_reaction(recent_posts_cache: {},
                         session, handle: str, base_dir: str,
                         http_prefix: str, domain: str, port: int,
                         onion_domain: str,
                         cached_webfingers: {},
                         person_cache: {}, message_json: {},
                         debug: bool,
                         signing_priv_key_pem: str,
                         max_recent_posts: int, translate: {},
                         allow_deletion: bool,
                         yt_replace_domain: str,
                         twitter_replacement_domain: str,
                         peertube_instances: [],
                         loops_instances: [],
                         allow_local_network_access: bool,
                         theme_name: str, system_language: str,
                         max_like_count: int, cw_lists: {},
                         lists_enabled: str, bold_reading: bool,
                         dogwhistles: {},
                         min_images_for_accounts: [],
                         buy_sites: {},
                         auto_cw_cache: {},
                         mitm_servers: [],
                         instance_software: {},
                         block_military: {},
                         block_government: {},
                         block_bluesky: {},
                         block_nostr: {}) -> bool:
    """Receives an zot-style emoji reaction within the POST section of
    HTTPServer A zot style emoji reaction is an ordinary reply Note whose
    content is exactly one emoji
    """
    if not has_actor(message_json, debug):
        return False
    if not has_object_dict(message_json):
        return False
    if not message_json['object'].get('type'):
        return False
    if not isinstance(message_json['object']['type'], str):
        return False
    if message_json['object']['type'] != 'Note':
        return False
    if 'content' not in message_json['object']:
        if debug:
            print('DEBUG: ' + message_json['object']['type'] +
                  ' has no "content"')
        return False
    reply_id = get_reply_to(message_json['object'])
    if not reply_id:
        if debug:
            print('DEBUG: ' + message_json['object']['type'] +
                  ' has no "inReplyTo"')
        return False
    if not isinstance(message_json['object']['content'], str):
        if debug:
            print('DEBUG: ' + message_json['object']['type'] +
                  ' content is not string')
        return False
    if len(message_json['object']['content']) > 4:
        if debug:
            print('DEBUG: content is too long to be an emoji reaction')
        return False
    if not isinstance(reply_id, str):
        if debug:
            print('DEBUG: ' + message_json['object']['type'] +
                  ' inReplyTo is not string')
        return False
    actor_url = get_actor_from_post(message_json)
    if not valid_emoji_content(message_json['object']['content']):
        print('_receive_zot_reaction: Invalid emoji reaction: "' +
              message_json['object']['content'] + '" from ' +
              actor_url)
        return False
    if not has_users_path(actor_url):
        if debug:
            print('DEBUG: "users" or "profile" missing from actor in ' +
                  message_json['object']['type'])
        return False
    if '/statuses/' not in reply_id:
        if debug:
            print('DEBUG: "statuses" missing from inReplyTo in ' +
                  message_json['object']['type'])
        return False
    handle_dir = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        print('DEBUG: unknown recipient of zot emoji reaction - ' + handle)
    if is_a_file(handle_dir + '/.hideReactionButton'):
        print('Zot emoji reaction rejected by ' + handle +
              ' due to their settings')
        return True
    # if this post in the outbox of the person?
    handle_name = handle.split('@')[0]
    handle_dom = handle.split('@')[1]

    post_reaction_id = get_reply_to(message_json['object'])
    emoji_content = remove_html(message_json['object']['content'])
    if not emoji_content:
        if debug:
            print('DEBUG: zot emoji reaction has no content')
        return True
    post_filename = locate_post(base_dir, handle_name, handle_dom,
                                post_reaction_id)
    if not post_filename:
        if debug:
            print('DEBUG: ' +
                  'zot emoji reaction post not found in inbox or outbox')
            print(post_reaction_id)
        return True
    if debug:
        print('DEBUG: zot emoji reaction post found in inbox')

    reaction_actor = get_actor_from_post(message_json)
    handle_name = handle.split('@')[0]
    handle_dom = handle.split('@')[1]
    if not _already_reacted(base_dir,
                            handle_name, handle_dom,
                            post_reaction_id,
                            reaction_actor,
                            emoji_content):
        _reaction_notify(base_dir, domain, onion_domain, handle,
                         reaction_actor, post_reaction_id, emoji_content)
    update_reaction_collection(recent_posts_cache, base_dir, post_filename,
                               post_reaction_id, reaction_actor,
                               handle_name, domain, debug, None, emoji_content)
    # regenerate the html
    reaction_post_json = load_json(post_filename)
    if reaction_post_json:
        if reaction_post_json.get('type'):
            if reaction_post_json['type'] == 'Announce' and \
               reaction_post_json.get('object'):
                if isinstance(reaction_post_json['object'], str):
                    announce_reaction_url = reaction_post_json['object']
                    announce_reaction_filename = \
                        locate_post(base_dir, handle_name,
                                    domain, announce_reaction_url)
                    if announce_reaction_filename:
                        post_reaction_id = announce_reaction_url
                        post_filename = announce_reaction_filename
                        update_reaction_collection(recent_posts_cache,
                                                   base_dir,
                                                   post_filename,
                                                   post_reaction_id,
                                                   reaction_actor,
                                                   handle_name,
                                                   domain, debug, None,
                                                   emoji_content)
        if reaction_post_json:
            if debug:
                cached_post_filename = \
                    get_cached_post_filename(base_dir, handle_name, domain,
                                             reaction_post_json)
                print('Reaction post json: ' + str(reaction_post_json))
                print('Reaction post nickname: ' + handle_name + ' ' + domain)
                print('Reaction post cache: ' + str(cached_post_filename))
            page_number: int = 1
            show_published_date_only: bool = False
            show_individual_post_icons: bool = True
            manually_approve_followers = \
                follower_approval_active(base_dir, handle_name, domain)
            not_dm = not is_dm(reaction_post_json)
            timezone = get_account_timezone(base_dir, handle_name, domain)
            mitm: bool = False
            test_filename = post_filename.replace('.json', '') + '.mitm'
            if is_a_file(test_filename):
                mitm = True
            minimize_all_images: bool = False
            if handle_name in min_images_for_accounts:
                minimize_all_images = True
            # get the list of mutuals for the current account
            mutuals_list: list[str] = \
                get_mutuals_of_person(base_dir, handle_name, domain)
            individual_post_as_html(signing_priv_key_pem, False,
                                    recent_posts_cache, max_recent_posts,
                                    translate, page_number, base_dir,
                                    session, cached_webfingers, person_cache,
                                    handle_name, domain, port,
                                    reaction_post_json,
                                    None, True, allow_deletion,
                                    http_prefix, __version__,
                                    'inbox',
                                    yt_replace_domain,
                                    twitter_replacement_domain,
                                    show_published_date_only,
                                    peertube_instances,
                                    loops_instances,
                                    allow_local_network_access,
                                    theme_name, system_language,
                                    max_like_count, not_dm,
                                    show_individual_post_icons,
                                    manually_approve_followers,
                                    False, True, False, cw_lists,
                                    lists_enabled, timezone, mitm,
                                    bold_reading, dogwhistles,
                                    minimize_all_images, None,
                                    buy_sites, auto_cw_cache,
                                    mitm_servers,
                                    instance_software,
                                    mutuals_list,
                                    block_military,
                                    block_government,
                                    block_bluesky,
                                    block_nostr)
    return True


def receive_bookmark(recent_posts_cache: {},
                     session, handle: str, base_dir: str,
                     http_prefix: str, domain: str, port: int,
                     cached_webfingers: {},
                     person_cache: {}, message_json: {},
                     debug: bool, signing_priv_key_pem: str,
                     max_recent_posts: int, translate: {},
                     allow_deletion: bool,
                     yt_replace_domain: str,
                     twitter_replacement_domain: str,
                     peertube_instances: [],
                     loops_instances: [],
                     allow_local_network_access: bool,
                     theme_name: str, system_language: str,
                     max_like_count: int, cw_lists: {},
                     lists_enabled: {}, bold_reading: bool,
                     dogwhistles: {},
                     min_images_for_accounts: [],
                     buy_sites: {},
                     auto_cw_cache: {},
                     mitm_servers: [],
                     instance_software: {},
                     block_military: {},
                     block_government: {},
                     block_bluesky: {},
                     block_nostr: {}) -> bool:
    """Receives a bookmark activity within the POST section of HTTPServer
    """
    if not message_json.get('type'):
        return False
    if message_json['type'] != 'Add':
        return False
    if not has_actor(message_json, debug):
        return False
    if not message_json.get('target'):
        if debug:
            print('DEBUG: no target in inbox bookmark Add')
        return False
    if not has_object_string_type(message_json, debug):
        return False
    if not isinstance(message_json['target'], str):
        if debug:
            print('DEBUG: inbox bookmark Add target is not string')
        return False
    domain_full = get_full_domain(domain, port)
    nickname = handle.split('@')[0]
    actor_url = get_actor_from_post(message_json)
    if not actor_url.endswith(domain_full + '/users/' + nickname):
        if debug:
            print('DEBUG: inbox bookmark Add unexpected actor')
        return False
    if not message_json['target'].endswith(actor_url +
                                           '/tlbookmarks'):
        if debug:
            print('DEBUG: inbox bookmark Add target invalid ' +
                  message_json['target'])
        return False
    if message_json['object']['type'] != 'Document':
        if debug:
            print('DEBUG: inbox bookmark Add type is not Document')
        return False
    if not message_json['object'].get('url'):
        if debug:
            print('DEBUG: inbox bookmark Add missing url')
        return False
    url_str = get_url_from_post(message_json['object']['url'])
    if '/statuses/' not in url_str:
        if debug:
            print('DEBUG: inbox bookmark Add missing statuses un url')
        return False
    if debug:
        print('DEBUG: c2s inbox bookmark Add request arrived in outbox')

    message_url2 = remove_html(url_str)
    message_url = remove_id_ending(message_url2)
    domain = remove_domain_port(domain)
    post_filename = locate_post(base_dir, nickname, domain, message_url)
    if not post_filename:
        if debug:
            print('DEBUG: c2s inbox like post not found in inbox or outbox')
            print(message_url)
        return True

    update_bookmarks_collection(recent_posts_cache, base_dir, post_filename,
                                message_url2, actor_url, domain, debug)
    # regenerate the html
    bookmarked_post_json = load_json(post_filename)
    if bookmarked_post_json:
        if debug:
            cached_post_filename = \
                get_cached_post_filename(base_dir, nickname, domain,
                                         bookmarked_post_json)
            print('Bookmarked post json: ' + str(bookmarked_post_json))
            print('Bookmarked post nickname: ' + nickname + ' ' + domain)
            print('Bookmarked post cache: ' + str(cached_post_filename))
        page_number: int = 1
        show_published_date_only: bool = False
        show_individual_post_icons: bool = True
        manually_approve_followers = \
            follower_approval_active(base_dir, nickname, domain)
        not_dm = not is_dm(bookmarked_post_json)
        timezone = get_account_timezone(base_dir, nickname, domain)
        mitm: bool = False
        test_filename = post_filename.replace('.json', '') + '.mitm'
        if is_a_file(test_filename):
            mitm = True
        minimize_all_images: bool = False
        if nickname in min_images_for_accounts:
            minimize_all_images = True
        # get the list of mutuals for the current account
        mutuals_list: list[str] = \
            get_mutuals_of_person(base_dir, nickname, domain)
        individual_post_as_html(signing_priv_key_pem, False,
                                recent_posts_cache, max_recent_posts,
                                translate, page_number, base_dir,
                                session, cached_webfingers, person_cache,
                                nickname, domain, port, bookmarked_post_json,
                                None, True, allow_deletion,
                                http_prefix, __version__,
                                'inbox',
                                yt_replace_domain,
                                twitter_replacement_domain,
                                show_published_date_only,
                                peertube_instances,
                                loops_instances,
                                allow_local_network_access,
                                theme_name, system_language,
                                max_like_count, not_dm,
                                show_individual_post_icons,
                                manually_approve_followers,
                                False, True, False, cw_lists,
                                lists_enabled, timezone, mitm,
                                bold_reading, dogwhistles,
                                minimize_all_images, None,
                                buy_sites, auto_cw_cache,
                                mitm_servers,
                                instance_software,
                                mutuals_list,
                                block_military,
                                block_government,
                                block_bluesky,
                                block_nostr)
    return True


def _receive_delete_feature_authorization(handle: str, base_dir: str,
                                          http_prefix: str, domain: str,
                                          message_json: {},
                                          debug: bool) -> bool:
    """Receives a Delete activity within the POST section of HTTPServer
    See the revocation section of
    https://codeberg.org/fediverse/fep/src/branch/main/fep/7aa9/fep-7aa9.md
    """
    if not has_object_dict(message_json):
        return False
    if not message_json.get('actor'):
        return False
    if not message_json['object'].get('id'):
        return False
    if not message_json['object'].get('type'):
        return False
    if not message_json['object'].get('interactionTarget'):
        return False
    if not isinstance(message_json['actor'], str):
        return False
    if not isinstance(message_json['object']['id'], str):
        return False
    if not isinstance(message_json['object']['type'], str):
        return False
    if not isinstance(message_json['object']['interactionTarget'], str):
        return False
    if message_json['object']['type'] != 'FeatureAuthorization':
        return False
    if message_json['object']['interactionTarget'] != message_json['actor']:
        return False
    if '/users/' not in message_json['object']['id']:
        return False
    if http_prefix + '://' + domain not in message_json['object']['id']:
        return False
    handle_nickname = handle.split('@')[0]
    handle_domain = handle.split('@')[1]
    account_dir = acct_dir(base_dir, handle_nickname, handle_domain)
    # the featured url is typically an actor
    featured_url = message_json['object']['interactionTarget']
    granted_filename = \
        account_dir + '/stamps/granted/' + featured_url.replace('/', '#')
    if is_a_file(granted_filename):
        if erase_file(granted_filename,
                      "EX: unable to remove feature authorization " +
                      granted_filename):
            if debug:
                print('Revoked feature authorization ' + granted_filename)
    # remove link from featured collections
    collection_filename: str = account_dir + '/featured_collections.txt'
    collections_text = ''
    if text_in_file(featured_url, collection_filename, True):
        collections_text = load_string(collection_filename,
                                       'EX: unable to load ' +
                                       'featured_collections.txt of ' +
                                       handle_nickname)
    if collections_text:
        if not collections_text.endswith('\n'):
            collections_text += '\n'
        entries_removed = False
        if featured_url + '\n' in collections_text:
            collections_text = \
                collections_text.replace(featured_url + '\n', '')
            entries_removed = True
        featured_nickname = get_nickname_from_actor(featured_url)
        featured_domain, featured_port = get_domain_from_actor(featured_url)
        if featured_nickname and featured_domain:
            featured_domain_full = \
                get_full_domain(featured_domain, featured_port)
            featured_handle = featured_nickname + '@' + featured_domain_full
            if featured_handle + '\n' in collections_text:
                collections_text = \
                    collections_text.replace(featured_handle + '\n', '')
                entries_removed = True
        if entries_removed:
            save_string(collections_text, collection_filename,
                        'EX: unable to save collections after removal of ' +
                        featured_url)
            if debug:
                print('Unauthorized link removed from featured collections ' +
                      featured_url + ' ' + collection_filename)
    return True


def receive_delete(handle: str, base_dir: str,
                   http_prefix: str, domain: str, port: int,
                   message_json: {},
                   debug: bool, allow_deletion: bool,
                   recent_posts_cache: {}) -> bool:
    """Receives a Delete activity within the POST section of HTTPServer
    """
    if message_json['type'] != 'Delete':
        return False
    if not has_actor(message_json, debug):
        return False
    if debug:
        print('DEBUG: Delete activity arrived')
    if has_object_dict(message_json):
        if message_json['object'].get('type') and \
           message_json['object'].get('id'):
            if isinstance(message_json['object']['type'], str) and \
               isinstance(message_json['object']['id'], str):
                if message_json['object']['type'] == 'Tombstone':
                    delete_url = message_json['id']
                    domain_full = get_full_domain(domain, port)
                    delete_prefix = http_prefix + '://' + domain_full + '/'
                    actor_url = get_actor_from_post(message_json)
                    if (not allow_deletion and
                        (not delete_url.startswith(delete_prefix) or
                         not actor_url.startswith(delete_prefix))):
                        return False
                    if delete_url.startswith(delete_prefix):
                        # Don't accept tombstone posts on this instance
                        return True
                    message_id = remove_id_ending(delete_url)
                    remove_moderation_post_from_index(base_dir, message_id,
                                                      debug)
                    handle_nickname = handle.split('@')[0]
                    handle_domain = handle.split('@')[1]
                    post_filename = locate_post(base_dir, handle_nickname,
                                                handle_domain, message_id)
                    if not post_filename:
                        if debug:
                            print('DEBUG: ' +
                                  'delete tombstone post not found in ' +
                                  'inbox or outbox')
                            print(message_id)
                        return True
                    delete_post(base_dir, http_prefix, handle_nickname,
                                handle_domain, post_filename, debug,
                                recent_posts_cache, True)
                    if debug:
                        print('DEBUG: tombstone post deleted - ' +
                              post_filename)
                    return True

    if not has_object_string(message_json, debug):
        return _receive_delete_feature_authorization(handle, base_dir,
                                                     http_prefix, domain,
                                                     message_json, debug)
    delete_url = message_json['object']
    domain_full = get_full_domain(domain, port)
    delete_prefix = http_prefix + '://' + domain_full + '/'
    actor_url = get_actor_from_post(message_json)
    if (not allow_deletion and
        (not delete_url.startswith(delete_prefix) or
         not actor_url.startswith(delete_prefix))):
        if debug:
            print('DEBUG: delete not permitted from other instances')
        return False
    if not message_json.get('to'):
        if debug:
            print('DEBUG: ' + message_json['type'] + ' has no "to" list')
        return False
    if not has_users_path(actor_url):
        if debug:
            print('DEBUG: ' +
                  '"users" or "profile" missing from actor in ' +
                  message_json['type'])
        return False
    if '/statuses/' not in delete_url:
        if debug:
            print('DEBUG: "statuses" missing from object in ' +
                  message_json['type'])
        return False
    if actor_url not in delete_url:
        if debug:
            print('DEBUG: actor is not the owner of the post to be deleted')
    handle_dir = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        print('DEBUG: unknown recipient of like - ' + handle)
    # if this post in the outbox of the person?
    message_id = remove_id_ending(delete_url)
    remove_moderation_post_from_index(base_dir, message_id, debug)
    handle_nickname = handle.split('@')[0]
    handle_domain = handle.split('@')[1]
    post_filename = locate_post(base_dir, handle_nickname,
                                handle_domain, message_id)
    if not post_filename:
        if debug:
            print('DEBUG: delete post not found in inbox or outbox')
            print(message_id)
        return True
    delete_post(base_dir, http_prefix, handle_nickname,
                handle_domain, post_filename, debug,
                recent_posts_cache, True)
    if debug:
        print('DEBUG: post deleted - ' + post_filename)

    # also delete any local blogs saved to the news actor
    if handle_nickname != 'news' and handle_domain == domain_full:
        post_filename = locate_post(base_dir, 'news',
                                    handle_domain, message_id)
        if post_filename:
            delete_post(base_dir, http_prefix, 'news',
                        handle_domain, post_filename, debug,
                        recent_posts_cache, True)
            if debug:
                print('DEBUG: blog post deleted - ' + post_filename)
    return True


def receive_announce(recent_posts_cache: {},
                     session, handle: str, base_dir: str,
                     http_prefix: str,
                     domain: str,
                     onion_domain: str, i2p_domain: str,
                     yggdrasil_domain: str, port: int,
                     cached_webfingers: {},
                     person_cache: {}, message_json: {},
                     debug: bool, translate: {},
                     yt_replace_domain: str,
                     twitter_replacement_domain: str,
                     allow_local_network_access: bool,
                     theme_name: str, system_language: str,
                     signing_priv_key_pem: str,
                     max_recent_posts: int,
                     allow_deletion: bool,
                     peertube_instances: [],
                     loops_instances: [],
                     max_like_count: int, cw_lists: {},
                     lists_enabled: str, bold_reading: bool,
                     dogwhistles: {}, mitm: bool,
                     min_images_for_accounts: [],
                     buy_sites: {},
                     languages_understood: [],
                     auto_cw_cache: {},
                     block_federated: [],
                     mitm_servers: [],
                     instance_software: {},
                     block_military: {},
                     block_government: {},
                     block_bluesky: {},
                     block_nostr: {},
                     max_hashtags: int) -> bool:
    """Receives an announce activity within the POST section of HTTPServer
    """
    if message_json['type'] != 'Announce':
        return False
    if '@' not in handle:
        if debug:
            print('DEBUG: bad handle ' + handle)
        return False
    if not has_actor(message_json, debug):
        return False
    if debug:
        print('DEBUG: receiving announce on ' + handle)
    is_quote: bool = False
    if not has_object_string(message_json, debug):
        if not is_quote_toot(message_json, ''):
            return False
        else:
            is_quote = True
    if not message_json.get('to'):
        if debug:
            print('DEBUG: ' + message_json['type'] + ' has no "to" list')
        return False
    actor_url = get_actor_from_post(message_json)
    if not has_users_path(actor_url):
        print('WARN: unknown users path ' + actor_url)
        if debug:
            print('DEBUG: ' +
                  '"users" or "profile" missing from actor in ' +
                  message_json['type'])
        return False
    if is_self_announce(message_json):
        if debug:
            print('DEBUG: self-boost rejected')
        return False
    if not is_quote:
        announce_url = str(message_json['object'])
    else:
        announce_url = get_quote_toot_url(message_json)

    # Check that the domain of the announced post is not blocked
    handle_nickname = handle.split('@')[0]
    test_text = str(message_json)
    if handle_nickname in block_military:
        if block_military[handle_nickname] is True and \
           contains_military_domain(test_text):
            print('BLOCK: ' + handle_nickname +
                  ' blocked military domain announce')
            return False
    if handle_nickname in block_government:
        if block_government[handle_nickname] is True and \
           contains_government_domain(test_text):
            print('BLOCK: ' + handle_nickname +
                  ' blocked government domain announce')
            return False
    if handle_nickname in block_bluesky:
        if block_bluesky[handle_nickname] is True and \
           contains_bluesky_domain(test_text):
            print('BLOCK: ' + handle_nickname +
                  ' blocked bluesky domain announce')
            return False
    if handle_nickname in block_nostr:
        if block_nostr[handle_nickname] is True and \
           contains_nostr_domain(test_text):
            print('BLOCK: ' + handle_nickname +
                  ' blocked nostr domain announce')
            return False

    if not has_users_path(announce_url):
        # log any unrecognised statuses
        if not contains_statuses(announce_url):
            print('WARN: unknown statuses path ' + announce_url)
        if debug:
            print('DEBUG: ' +
                  '"users", "channel" or "profile" missing in ' +
                  message_json['type'])
        return False

    blocked_cache = {}
    prefixes = get_protocol_prefixes()
    # is the domain of the announce actor blocked?
    object_domain = announce_url
    for prefix in prefixes:
        object_domain = object_domain.replace(prefix, '')
    if '/' in object_domain:
        object_domain = object_domain.split('/')[0]
    if is_blocked_domain(base_dir, object_domain, None, block_federated):
        if debug:
            print('DEBUG: announced domain is blocked')
        return False
    object_nickname = get_nickname_from_actor(announce_url)
    if object_nickname:
        if not valid_nickname(object_domain, object_nickname):
            print('WARN: receive_announce object invalid nickname ' +
                  str(object_nickname) + '@' + str(object_domain) + ' ' +
                  str(announce_url))
            return False
        if is_blocked_nickname(base_dir, object_nickname):
            if debug:
                print('DEBUG: receive_announce object nickname is blocked')
            return False

    handle_dir = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        print('DEBUG: unknown recipient of announce - ' + handle)

    # is the announce actor blocked?
    nickname = handle.split('@')[0]
    actor_nickname = get_nickname_from_actor(actor_url)
    if not actor_nickname:
        print('WARN: _receive_announce no actor_nickname')
        return False
    actor_domain, _ = get_domain_from_actor(actor_url)
    if not actor_domain:
        print('WARN: _receive_announce no actor_domain')
        return False
    if is_blocked_nickname(base_dir, actor_nickname):
        if debug:
            print('DEBUG: announced nickname is blocked')
        return False
    if is_blocked(base_dir, nickname, domain, actor_nickname, actor_domain,
                  None, block_federated):
        print('Receive announce blocked for actor: ' +
              actor_nickname + '@' + actor_domain)
        return False
    actor_handle = actor_nickname + '@' + actor_domain

    # Are announces permitted from the given actor?
    if not allowed_announce(base_dir, nickname, domain,
                            actor_nickname, actor_domain, actor_handle):
        print('Announce not allowed for: ' +
              actor_nickname + '@' + actor_domain)
        return False

    # also check the actor for the object url being announced
    if object_nickname:
        if is_blocked(base_dir, nickname, domain,
                      object_nickname, object_domain,
                      None, block_federated):
            print('Receive announce object blocked for actor: ' +
                  object_nickname + '@' + object_domain)
            return False

    # is this post in the inbox or outbox of the account?
    post_filename = locate_post(base_dir, nickname, domain, announce_url)
    if not post_filename:
        if debug:
            print('DEBUG: announce post not found in inbox or outbox')
            print(announce_url)
        return True
    # add actor to the list of announcers for a post
    actor_url = get_actor_from_post(message_json)
    update_announce_collection(recent_posts_cache, base_dir, post_filename,
                               actor_url, nickname, domain, debug)
    if debug:
        print('DEBUG: Downloading announce post ' + actor_url +
              ' -> ' + announce_url)
    domain_full = get_full_domain(domain, port)

    # Generate html. This also downloads the announced post.
    page_number: int = 1
    show_published_date_only: bool = False
    show_individual_post_icons: bool = True
    manually_approve_followers = \
        follower_approval_active(base_dir, nickname, domain)
    not_dm = True
    if debug:
        print('Generating html for announce ' + message_json['id'])
    timezone = get_account_timezone(base_dir, nickname, domain)

    if mitm:
        post_filename_mitm = \
            post_filename.replace('.json', '') + '.mitm'
        save_flag_file(post_filename_mitm,
                       'EX: unable to write mitm ' + post_filename_mitm)
    minimize_all_images = False
    if nickname in min_images_for_accounts:
        minimize_all_images = True

    show_vote_posts = True
    show_vote_file = acct_dir(base_dir, nickname, domain) + '/.noVotes'
    if is_a_file(show_vote_file):
        show_vote_posts = False

    # get the list of mutuals for the current account
    mutuals_list: list[str] = \
        get_mutuals_of_person(base_dir, nickname, domain)

    announce_html = \
        individual_post_as_html(signing_priv_key_pem, True,
                                recent_posts_cache, max_recent_posts,
                                translate, page_number, base_dir,
                                session, cached_webfingers, person_cache,
                                nickname, domain, port, message_json,
                                None, True, allow_deletion,
                                http_prefix, __version__,
                                'inbox',
                                yt_replace_domain,
                                twitter_replacement_domain,
                                show_published_date_only,
                                peertube_instances,
                                loops_instances,
                                allow_local_network_access,
                                theme_name, system_language,
                                max_like_count, not_dm,
                                show_individual_post_icons,
                                manually_approve_followers,
                                False, True, False, cw_lists,
                                lists_enabled, timezone, mitm,
                                bold_reading, dogwhistles,
                                minimize_all_images, None,
                                buy_sites, auto_cw_cache,
                                mitm_servers,
                                instance_software,
                                mutuals_list,
                                block_military,
                                block_government,
                                block_bluesky,
                                block_nostr)
    if not announce_html:
        print('WARN: Unable to generate html for announce ' +
              str(message_json))
    else:
        if debug:
            announce_html2 = remove_eol(announce_html)
            print('Generated announce html ' + announce_html2)

    post_json_object = download_announce(session, base_dir,
                                         http_prefix,
                                         nickname, domain,
                                         message_json,
                                         __version__,
                                         yt_replace_domain,
                                         twitter_replacement_domain,
                                         allow_local_network_access,
                                         recent_posts_cache, debug,
                                         system_language,
                                         domain_full, person_cache,
                                         signing_priv_key_pem,
                                         blocked_cache, block_federated,
                                         bold_reading,
                                         show_vote_posts,
                                         languages_understood,
                                         mitm_servers,
                                         block_military,
                                         block_government,
                                         block_bluesky,
                                         block_nostr)
    # are annouced/boosted replies allowed?
    announce_denied: bool = False
    if post_json_object:
        if has_object_dict(post_json_object):
            if post_json_object['object'].get('inReplyTo'):
                account_dir = acct_dir(base_dir, nickname, domain)
                no_reply_boosts_filename = account_dir + '/.noReplyBoosts'
                if is_a_file(no_reply_boosts_filename):
                    post_json_object = None
                    announce_denied = True

    if not post_json_object:
        if not announce_denied:
            print('WARN: unable to download announce: ' + str(message_json))
        else:
            print('REJECT: Announce/Boost of reply denied ' +
                  actor_url + ' 🔁 ' + announce_url)
        not_in_onion: bool = True
        if onion_domain:
            if onion_domain in announce_url:
                not_in_onion = False
        if domain not in announce_url and not_in_onion:
            if is_a_file(post_filename):
                # if the announce can't be downloaded then remove it
                ex_text = \
                    'EX: _receive_announce unable to delete ' + \
                    str(post_filename)
                erase_file(post_filename, ex_text)
    else:
        if debug:
            actor_url = get_actor_from_post(message_json)
            print('DEBUG: Announce post downloaded for ' +
                  actor_url + ' -> ' + announce_url)

        store_hash_tags(base_dir, nickname, domain,
                        http_prefix, domain_full,
                        post_json_object, translate, session,
                        max_hashtags)
        # Try to obtain the actor for this person
        # so that their avatar can be shown
        lookup_actor = None
        if post_json_object.get('attributedTo'):
            attrib = get_attributed_to(post_json_object['attributedTo'])
            if attrib:
                if not contains_invalid_actor_url_chars(attrib):
                    lookup_actor = attrib
        else:
            if has_object_dict(post_json_object):
                if post_json_object['object'].get('attributedTo'):
                    attrib_field = post_json_object['object']['attributedTo']
                    attrib = get_attributed_to(attrib_field)
                    if attrib:
                        if not contains_invalid_actor_url_chars(attrib):
                            lookup_actor = attrib
        if lookup_actor:
            lookup_actor = get_actor_from_post_id(lookup_actor)
            if lookup_actor:
                if is_recent_post(post_json_object, 3):
                    if not is_a_file(post_filename + '.tts'):
                        domain_full = get_full_domain(domain, port)
                        update_speaker(base_dir, http_prefix,
                                       nickname, domain, domain_full,
                                       post_json_object, person_cache,
                                       translate, lookup_actor,
                                       theme_name, system_language,
                                       'inbox')
                        save_flag_file(post_filename + '.tts',
                                       'EX: unable to write recent post ' +
                                       post_filename)

                if debug:
                    print('DEBUG: Obtaining actor for announce post ' +
                          lookup_actor)
                for tries in range(6):
                    pub_key = \
                        get_person_pub_key(base_dir, session, lookup_actor,
                                           person_cache, debug,
                                           __version__, http_prefix,
                                           domain, onion_domain,
                                           i2p_domain,
                                           yggdrasil_domain,
                                           signing_priv_key_pem,
                                           mitm_servers)
                    if pub_key:
                        if not isinstance(pub_key, dict):
                            if debug:
                                print('DEBUG: ' +
                                      'public key obtained for announce: ' +
                                      lookup_actor)
                        else:
                            if debug:
                                print('DEBUG: http error code returned for ' +
                                      'public key obtained for announce: ' +
                                      lookup_actor + ' ' + str(pub_key))
                        break

                    if debug:
                        print('DEBUG: Retry ' + str(tries + 1) +
                              ' obtaining actor for ' + lookup_actor)
                    time.sleep(5)
        if debug:
            print('DEBUG: announced/repeated post arrived in inbox')
    return True


def receive_question_vote(server, base_dir: str, nickname: str, domain: str,
                          http_prefix: str, handle: str, debug: bool,
                          post_json_object: {}, recent_posts_cache: {},
                          session, session_onion, session_i2p,
                          session_yggdrasil,
                          onion_domain: str, i2p_domain: str,
                          yggdrasil_domain: str, port: int,
                          federation_list: [], send_threads: [], post_log: [],
                          cached_webfingers: {}, person_cache: {},
                          signing_priv_key_pem: str,
                          max_recent_posts: int, translate: {},
                          allow_deletion: bool,
                          yt_replace_domain: str,
                          twitter_replacement_domain: str,
                          peertube_instances: [],
                          loops_instances: [],
                          allow_local_network_access: bool,
                          theme_name: str, system_language: str,
                          max_like_count: int,
                          cw_lists: {}, lists_enabled: bool,
                          bold_reading: bool, dogwhistles: {},
                          min_images_for_accounts: [],
                          buy_sites: {},
                          sites_unavailable: [],
                          auto_cw_cache: {},
                          mitm_servers: [],
                          instance_software: {}) -> None:
    """Updates the votes on a Question/poll
    """
    # if this is a reply to a question then update the votes
    question_json, question_post_filename = \
        question_update_votes(base_dir, nickname, domain,
                              post_json_object, debug)
    if not question_json:
        return
    if not question_post_filename:
        return

    remove_post_from_cache(question_json, recent_posts_cache)
    # ensure that the cached post is removed if it exists, so
    # that it then will be recreated
    cached_post_filename = \
        get_cached_post_filename(base_dir, nickname, domain, question_json)
    if cached_post_filename:
        if is_a_file(cached_post_filename):
            erase_file(cached_post_filename,
                       'EX: replytoQuestion unable to delete ' +
                       cached_post_filename)

    page_number: int = 1
    show_published_date_only: bool = False
    show_individual_post_icons: bool = True
    manually_approve_followers = \
        follower_approval_active(base_dir, nickname, domain)
    not_dm = not is_dm(question_json)
    timezone = get_account_timezone(base_dir, nickname, domain)
    mitm: bool = False
    test_filename = question_post_filename.replace('.json', '') + '.mitm'
    if is_a_file(test_filename):
        mitm = True
    minimize_all_images: bool = False
    if nickname in min_images_for_accounts:
        minimize_all_images = True
    # get the list of mutuals for the current account
    mutuals_list: list[str] = \
        get_mutuals_of_person(base_dir, nickname, domain)
    individual_post_as_html(signing_priv_key_pem, False,
                            recent_posts_cache, max_recent_posts,
                            translate, page_number, base_dir,
                            session, cached_webfingers, person_cache,
                            nickname, domain, port, question_json,
                            None, True, allow_deletion,
                            http_prefix, __version__,
                            'inbox',
                            yt_replace_domain,
                            twitter_replacement_domain,
                            show_published_date_only,
                            peertube_instances,
                            loops_instances,
                            allow_local_network_access,
                            theme_name, system_language,
                            max_like_count, not_dm,
                            show_individual_post_icons,
                            manually_approve_followers,
                            False, True, False, cw_lists,
                            lists_enabled, timezone, mitm,
                            bold_reading, dogwhistles,
                            minimize_all_images, None,
                            buy_sites, auto_cw_cache,
                            mitm_servers,
                            instance_software,
                            mutuals_list,
                            server.block_military,
                            server.block_government,
                            server.block_bluesky,
                            server.block_nostr)

    # add id to inbox index
    inbox_update_index('inbox', base_dir, handle,
                       question_post_filename, debug)

    # Is this a question created by this instance?
    id_prefix = http_prefix + '://' + domain
    if not question_json['object']['id'].startswith(id_prefix):
        return
    # if the votes on a question have changed then
    # send out an update
    question_json['type'] = 'Update'
    shared_items_federated_domains: list[str] = []
    shared_item_federation_tokens = {}
    send_to_followers_thread(server, session, session_onion, session_i2p,
                             session_yggdrasil,
                             base_dir, nickname, domain,
                             onion_domain, i2p_domain,
                             yggdrasil_domain, port,
                             http_prefix, federation_list,
                             send_threads, post_log,
                             cached_webfingers, person_cache,
                             post_json_object, debug, __version__,
                             shared_items_federated_domains,
                             shared_item_federation_tokens,
                             signing_priv_key_pem,
                             sites_unavailable, system_language,
                             mitm_servers)
