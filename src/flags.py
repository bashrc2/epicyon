__filename__ = "flags.py"
__author__ = "Bob Mottram"
__license__ = "AGPL3+"
__version__ = "1.7.0"
__maintainer__ = "Bob Mottram"
__email__ = "bob@libreserver.org"
__status__ = "Production"
__module_group__ = "Core"

import re
from src.timeFunctions import date_utcnow
from src.timeFunctions import get_published_date
from src.timeFunctions import date_from_string_format
from src.timeFunctions import date_epoch
from src.utils import get_full_domain
from src.utils import get_domain_from_actor
from src.utils import acct_dir
from src.utils import data_dir
from src.utils import get_config_param
from src.utils import evil_incarnate
from src.utils import get_local_network_addresses
from src.utils import get_attributed_to
from src.utils import is_dm
from src.utils import has_object_dict
from src.utils import locate_post
from src.utils import load_json
from src.utils import has_object_string_type
from src.utils import get_reply_to
from src.utils import text_in_file
from src.utils import get_group_paths
from src.formats import get_image_extensions
from src.quote import get_quote_toot_url
from src.data import load_string
from src.data import is_a_file


def is_featured_writer(base_dir: str, nickname: str, domain: str) -> bool:
    """Is the given account a featured writer, appearing in the features
    timeline on news instances?
    """
    features_blocked_filename: str = \
        acct_dir(base_dir, nickname, domain) + '/.nofeatures'
    return not is_a_file(features_blocked_filename)


def is_dormant(base_dir: str, nickname: str, domain: str, actor: str,
               dormant_months: int) -> bool:
    """Is the given followed actor dormant, from the standpoint
    of the given account
    """
    last_seen_filename: str = acct_dir(base_dir, nickname, domain) + \
        '/lastseen/' + actor.replace('/', '#') + '.txt'

    if not is_a_file(last_seen_filename):
        return False

    days_since_epoch_str: str = \
        load_string(last_seen_filename, 'EX: failed to read last seen ' +
                    last_seen_filename)
    if days_since_epoch_str is None:
        return False

    if days_since_epoch_str:
        days_since_epoch: int = int(days_since_epoch_str)
        curr_time = date_utcnow()
        curr_days_since_epoch: int = (curr_time - date_epoch()).days
        time_diff_months: int = \
            int((curr_days_since_epoch - days_since_epoch) / 30)
        if time_diff_months >= dormant_months:
            return True
    return False


def is_editor(base_dir: str, nickname: str) -> bool:
    """Returns true if the given nickname is an editor
    """
    editors_file = data_dir(base_dir) + '/editors.txt'

    if not is_a_file(editors_file):
        admin_name: str = get_config_param(base_dir, 'admin')
        if admin_name:
            if admin_name == nickname:
                return True
        return False

    lines: list[str] = \
        load_string(editors_file,
                    'EX: is_editor unable to read ' + editors_file)
    if lines is not None:
        lines = lines.split('\n')

    if not lines:
        admin_name: str = get_config_param(base_dir, 'admin')
        if admin_name:
            if admin_name == nickname:
                return True
    for editor in lines:
        editor: str = editor.strip('\n').strip('\r')
        if editor == nickname:
            return True
    return False


def is_artist(base_dir: str, nickname: str) -> bool:
    """Returns true if the given nickname is an artist
    """
    artists_file: str = data_dir(base_dir) + '/artists.txt'

    if not is_a_file(artists_file):
        admin_name: str = get_config_param(base_dir, 'admin')
        if admin_name:
            if admin_name == nickname:
                return True
        return False

    lines: list[str] = \
        load_string(artists_file,
                    'EX: is_artist unable to read ' + artists_file)
    if lines is not None:
        lines = lines.split('\n')

    if not lines:
        admin_name: str = get_config_param(base_dir, 'admin')
        if admin_name:
            if admin_name == nickname:
                return True
    for artist in lines:
        artist: str = artist.strip('\n').strip('\r')
        if artist == nickname:
            return True
    return False


def is_image_file(filename: str) -> bool:
    """Is the given filename an image?
    """
    for ext in get_image_extensions():
        if filename.endswith('.' + ext):
            return True
    return False


def is_system_account(nickname: str) -> bool:
    """Returns true if the given nickname is a system account
    """
    if nickname in ('news', 'inbox'):
        return True
    return False


def is_memorial_account(base_dir: str, nickname: str) -> bool:
    """Returns true if the given nickname is a memorial account
    """
    memorial_file: str = data_dir(base_dir) + '/memorial'
    if not is_a_file(memorial_file):
        return False
    memorial_list: list[str] = \
        load_string(memorial_file,
                    'EX: unable to read ' + memorial_file)
    if memorial_list is not None:
        memorial_list = memorial_list.split('\n')
    if nickname in memorial_list:
        return True
    return False


def is_suspended(base_dir: str, nickname: str) -> bool:
    """Returns true if the given nickname is suspended
    """
    admin_nickname: str = get_config_param(base_dir, 'admin')
    if not admin_nickname:
        return False
    if nickname == admin_nickname:
        return False

    suspended_filename: str = data_dir(base_dir) + '/suspended.txt'
    if is_a_file(suspended_filename):
        lines: list[str] = \
            load_string(suspended_filename,
                        'EX: is_suspended unable to read ' +
                        suspended_filename)
        if lines is not None:
            lines = lines.split('\n')

        for suspended in lines:
            if suspended.strip('\n').strip('\r') == nickname:
                return True
    return False


def is_evil(domain: str) -> bool:
    """ https://www.youtube.com/watch?v=5qw1hcevmdU
    """
    if not isinstance(domain, str):
        print('WARN: Malformed domain ' + str(domain))
        return True
    # if a domain contains any of these strings then it is
    # declaring itself to be hostile
    evil_emporium: list[str] = (
        'nazi', 'extremis', 'extreemis', 'gendercritic',
        'kiwifarm', 'illegal', 'raplst', 'rapist', 'loli.',
        'rapl.st', 'rapi.st', 'antivax', 'plandemic', 'terror'
    )
    for hostile_str in evil_emporium:
        if hostile_str in domain:
            return True
    evil_domains: list[str] = evil_incarnate()
    for concentrated_evil in evil_domains:
        if domain.endswith(concentrated_evil):
            return True
    return False


def is_local_network_address(ip_address: str) -> bool:
    """Is the given ip address local?
    """
    local_ips: list[str] = get_local_network_addresses()
    for ip_addr in local_ips:
        if ip_address.startswith(ip_addr):
            return True
    return False


def is_reminder(post_json_object: {}) -> bool:
    """Returns true if the given post is a reminder
    """
    if not is_dm(post_json_object):
        return False
    if not post_json_object['object'].get('to'):
        return False
    if not post_json_object['object'].get('attributedTo'):
        return False
    if not post_json_object['object'].get('tag'):
        return False
    if not isinstance(post_json_object['object']['to'], list):
        return False
    if len(post_json_object['object']['to']) != 1:
        return False
    if post_json_object['object']['to'][0] != \
       get_attributed_to(post_json_object['object']['attributedTo']):
        return False
    for tag in post_json_object['object']['tag']:
        if tag['type'] == 'Event':
            return True
    return False


def is_public_post_from_url(base_dir: str, nickname: str, domain: str,
                            post_url: str) -> bool:
    """Returns whether the given url is a public post
    """
    post_filename: str = locate_post(base_dir, nickname, domain, post_url)
    if not post_filename:
        return False
    post_json_object: dict = load_json(post_filename)
    if not post_json_object:
        return False
    return is_public_post(post_json_object)


def is_public_post(post_json_object: {}) -> bool:
    """Returns true if the given post is public
    """
    if not post_json_object.get('type'):
        return False
    if post_json_object['type'] != 'Create':
        return False
    if not has_object_dict(post_json_object):
        return False
    if not post_json_object['object'].get('to'):
        return False
    if isinstance(post_json_object['object']['to'], list):
        for recipient in post_json_object['object']['to']:
            if recipient.endswith('#Public') or \
               recipient == 'as:Public' or \
               recipient == 'Public':
                return True
    elif isinstance(post_json_object['object']['to'], str):
        if post_json_object['object']['to'].endswith('#Public') or \
           post_json_object['object']['to'].endswith('as:Public'):
            return True
    return False


def is_followers_post(post_json_object: {}) -> bool:
    """Returns true if the given post is to followers
    """
    if not post_json_object.get('type'):
        return False
    if post_json_object['type'] != 'Create':
        return False
    if not has_object_dict(post_json_object):
        return False
    if not post_json_object['object'].get('to'):
        return False
    if isinstance(post_json_object['object']['to'], list):
        for recipient in post_json_object['object']['to']:
            if recipient.endswith('/followers'):
                return True
    elif isinstance(post_json_object['object']['to'], str):
        if post_json_object['object']['to'].endswith('/followers'):
            return True
    return False


def is_unlisted_post(post_json_object: {}) -> bool:
    """Returns true if the given post is unlisted
    """
    if not post_json_object.get('type'):
        return False
    if post_json_object['type'] != 'Create':
        return False
    if not has_object_dict(post_json_object):
        return False
    if not post_json_object['object'].get('to'):
        return False
    if not post_json_object['object'].get('cc'):
        return False
    has_followers: bool = False
    if isinstance(post_json_object['object']['to'], list):
        for recipient in post_json_object['object']['to']:
            if recipient.endswith('/followers'):
                has_followers = True
                break
    elif isinstance(post_json_object['object']['to'], str):
        if post_json_object['object']['to'].endswith('/followers'):
            has_followers = True
    if not has_followers:
        return False
    if isinstance(post_json_object['object']['cc'], list):
        for recipient in post_json_object['object']['cc']:
            if recipient.endswith('#Public') or \
               recipient == 'as:Public' or \
               recipient == 'Public':
                return True
    elif isinstance(post_json_object['object']['cc'], str):
        if post_json_object['object']['cc'].endswith('#Public') or \
           post_json_object['object']['cc'].endswith('as:Public'):
            return True
    return False


def is_blog_post(post_json_object: {}) -> bool:
    """Is the given post a blog post?
    """
    if post_json_object['type'] != 'Create':
        return False
    if not has_object_dict(post_json_object):
        return False
    if not has_object_string_type(post_json_object, False):
        return False
    if 'content' not in post_json_object['object']:
        return False
    if post_json_object['object']['type'] != 'Article':
        return False
    return True


def is_news_post(post_json_object: {}) -> bool:
    """Is the given post a blog post?
    """
    return post_json_object.get('news')


def is_recent_post(post_json_object: {}, max_days: int) -> bool:
    """ Is the given post recent?
    """
    if not has_object_dict(post_json_object):
        return False
    if not post_json_object['object'].get('published'):
        return False
    if not isinstance(post_json_object['object']['published'], str):
        return False
    curr_time = date_utcnow()
    days_since_epoch: int = (curr_time - date_epoch()).days
    recently: int = days_since_epoch - max_days

    published_date_str: str = post_json_object['object']['published']
    if '.' in published_date_str:
        published_date_str = published_date_str.split('.')[0] + 'Z'

    published_date = \
        date_from_string_format(published_date_str,
                                ["%Y-%m-%dT%H:%M:%S%z"])
    if not published_date:
        print('EX: is_recent_post unrecognized published date ' +
              str(published_date_str))
        return False

    published_days_since_epoch: int = (published_date - date_epoch()).days
    if published_days_since_epoch < recently:
        return False
    return True


def is_chat_message(post_json_object: {}) -> bool:
    """Returns true if the given post is a chat message
    Note that is_dm should be checked before calling this
    """
    if post_json_object['type'] != 'Create':
        return False
    if not has_object_dict(post_json_object):
        return False
    if post_json_object['object']['type'] != 'ChatMessage':
        return False
    return True


def is_reply(post_json_object: {}, actor: str) -> bool:
    """Returns true if the given post is a reply to the given actor
    """
    if post_json_object['type'] != 'Create':
        return False
    if not has_object_dict(post_json_object):
        return False
    if post_json_object['object'].get('moderationStatus'):
        return False
    if post_json_object['object']['type'] not in ('Note', 'Event', 'Page',
                                                  'EncryptedMessage',
                                                  'ChatMessage', 'Article'):
        return False
    reply_id: str = get_reply_to(post_json_object['object'])
    if reply_id:
        if isinstance(reply_id, str):
            if reply_id.startswith(actor):
                return True
    if not post_json_object['object'].get('tag'):
        return False
    if not isinstance(post_json_object['object']['tag'], list):
        return False
    for tag in post_json_object['object']['tag']:
        if not tag.get('type'):
            continue
        if tag['type'] == 'Mention':
            if not tag.get('href'):
                continue
            if actor in tag['href']:
                return True
    return False


def is_pgp_encrypted(content: str) -> bool:
    """Returns true if the given content is PGP encrypted
    """
    if '--BEGIN PGP MESSAGE--' in content:
        if '--END PGP MESSAGE--' in content:
            return True
    return False


def invalid_ciphertext(content: str) -> bool:
    """Returns true if the given content contains an invalid key
    """
    if '----BEGIN ' in content or '----END ' in content:
        if not contains_pgp_public_key(content) and \
           not is_pgp_encrypted(content):
            return True
    return False


def contains_pgp_public_key(content: str) -> bool:
    """Returns true if the given content contains a PGP public key
    """
    if '--BEGIN PGP PUBLIC KEY BLOCK--' in content:
        if '--END PGP PUBLIC KEY BLOCK--' in content:
            return True
    return False


def contains_private_key(content: str) -> bool:
    """Returns true if the given content contains a PGP private key
    """
    if '--BEGIN PGP PRIVATE KEY BLOCK--' in content:
        if '--END PGP PRIVATE KEY BLOCK--' in content:
            return True
    if '--BEGIN RSA PRIVATE KEY--' in content:
        if '--END RSA PRIVATE KEY--' in content:
            return True
    return False


def is_float(value) -> bool:
    """Is the given value a float?
    """
    try:
        float(value)
        return True
    except ValueError:
        return False


def is_group_actor(base_dir: str, actor: str, person_cache: {},
                   debug: bool = False) -> bool:
    """Is the given actor a group?
    """
    person_cache_actor: str = None
    if person_cache:
        if person_cache.get(actor):
            if person_cache[actor].get('actor'):
                person_cache_actor = person_cache[actor]['actor']

    if person_cache_actor:
        if person_cache_actor.get('type'):
            if person_cache_actor['type'] == 'Group':
                if debug:
                    print('Cached actor ' + actor + ' has Group type')
                return True
        return False

    if debug:
        print('Actor ' + actor + ' not in cache')
    cached_actor_filename: str = \
        base_dir + '/cache/actors/' + (actor.replace('/', '#')) + '.json'
    if not is_a_file(cached_actor_filename):
        if debug:
            print('Cached actor file not found ' + cached_actor_filename)
        return False
    if text_in_file('"type": "Group"', cached_actor_filename):
        if debug:
            print('Group type found in ' + cached_actor_filename)
        return True
    return False


def is_group_account(base_dir: str, nickname: str, domain: str) -> bool:
    """Returns true if the given account is a group
    """
    account_filename: str = acct_dir(base_dir, nickname, domain) + '.json'
    if not is_a_file(account_filename):
        return False
    if text_in_file('"type": "Group"', account_filename):
        return True
    return False


def has_group_type(base_dir: str, actor: str, person_cache: {},
                   debug: bool = False) -> bool:
    """Does the given actor url have a group type?
    """
    # does the actor path clearly indicate that this is a group?
    # eg. https://lemmy/c/groupname
    group_paths: list[str] = get_group_paths()
    for grp_path in group_paths:
        if grp_path in actor:
            if debug:
                print('grpPath ' + grp_path + ' in ' + actor)
            return True
    # is there a cached actor which can be examined for Group type?
    return is_group_actor(base_dir, actor, person_cache, debug)


def is_quote_toot(post_json_object: str, content: str) -> bool:
    """Returns true if the given post is a quote toot / quote tweet
    """
    if get_quote_toot_url(post_json_object):
        return True
    # Twitter-style indicator
    if content:
        if 'QT: ' in content:
            return True
    return False


def is_right_to_left_text(text: str) -> bool:
    """Is the given text right to left?
    Persian \u0600-\u06FF
    Arabic \u0627-\u064a
    Hebrew/Yiddish \u0590-\u05FF\uFB2A-\uFB4E
    """
    unicode_str: str = '[\u0627-\u064a]|[\u0600-\u06FF]|' + \
        '[\u0590-\u05FF\uFB2A-\uFB4E]'
    pattern = re.compile(unicode_str)

    return len(re.findall(pattern, text)) > (len(text)/2)


def is_valid_date(date_str: str) -> bool:
    """is the given date valid?
    """
    if not isinstance(date_str, str):
        return False
    if '-' not in date_str:
        return False
    date_sections: list[str] = date_str.split('-')
    if len(date_sections) != 3:
        return False
    date_sect_ctr: int = 0
    for section_str in date_sections:
        if not section_str.isdigit():
            return False
        if date_sect_ctr == 0:
            date_year: int = int(section_str)
            if date_year < 1920 or date_year > 3000:
                return False
        elif date_sect_ctr == 1:
            date_month: int = int(section_str)
            if date_month < 1 or date_month > 12:
                return False
        elif date_sect_ctr == 2:
            date_day: int = int(section_str)
            if date_day < 1 or date_day > 31:
                return False
        date_sect_ctr += 1
    return True


def is_premium_account(base_dir: str, nickname: str, domain: str) -> bool:
    """ Is the given account a premium one?
    """
    premium_filename: str = acct_dir(base_dir, nickname, domain) + '/.premium'
    return is_a_file(premium_filename)


def url_permitted(url: str, federation_list: []) -> bool:
    """is the given url permitted?
    """
    if is_evil(url):
        return False
    if not federation_list:
        return True
    for domain in federation_list:
        if domain in url:
            return True
    return False


def is_corporate(server_name: str) -> bool:
    """Is the given server name a corporate leech?
    """
    server_lower: str = server_name.lower()
    if 'google' in server_lower or \
       'cloudflare' in server_lower or \
       'facebook' in server_lower or \
       'microsoft' in server_lower or \
       'github' in server_lower:
        return True
    return False


def can_reply_to(base_dir: str, nickname: str, domain: str,
                 post_url: str, reply_interval_hours: int,
                 curr_date_str: str = None,
                 post_json_object: {} = None) -> bool:
    """Is replying to the given local post permitted?
    This is a spam mitigation feature, so that spammers can't
    add a lot of replies to old post which you don't notice.
    """
    if '/statuses/' not in post_url:
        return True
    if not post_json_object:
        post_filename: str = locate_post(base_dir, nickname, domain, post_url)
        if not post_filename:
            # the post is not stored locally
            return True
        post_json_object: dict = load_json(post_filename)
    if not post_json_object:
        return False
    published = get_published_date(post_json_object)
    if not published:
        return False

    pub_date = date_from_string_format(published, ['%Y-%m-%dT%H:%M:%S%z'])
    if not pub_date:
        print('EX: can_reply_to unrecognized published date ' + str(published))
        return False
    if not curr_date_str:
        curr_date = date_utcnow()
    else:
        curr_date = \
            date_from_string_format(curr_date_str, ['%Y-%m-%dT%H:%M:%S%z'])
        if not curr_date:
            print('EX: can_reply_to unrecognized current date ' +
                  str(curr_date_str))
            return False
    hours_since_publication: int = \
        int((curr_date - pub_date).total_seconds() / 3600)
    if hours_since_publication < 0 or \
       hours_since_publication >= reply_interval_hours:
        return False
    return True


def local_only_is_local(message_json: {}, domain_full: str) -> bool:
    """Returns True if the given json post is verified as local only
    """
    if message_json['object']['localOnly'] is not True:
        return True

    # check that the to addresses are local
    if isinstance(message_json['object']['to'], list):
        for to_actor in message_json['object']['to']:
            to_domain, to_port = \
                get_domain_from_actor(to_actor)
            if not to_domain:
                continue
            to_domain_full = \
                get_full_domain(to_domain, to_port)
            if domain_full != to_domain_full:
                print("REJECT: inbox " +
                      "local only post isn't local " +
                      str(message_json))
                return False

    # check that the sender is local
    attrib_field: str | dict = message_json['object']['attributedTo']
    local_actor: str = get_attributed_to(attrib_field)
    local_domain, local_port = \
        get_domain_from_actor(local_actor)
    if local_domain:
        local_domain_full = \
            get_full_domain(local_domain, local_port)
        if domain_full != local_domain_full:
            print("REJECT: " +
                  "inbox local only post isn't local " +
                  str(message_json))
            return False
    return True


def is_moderator(base_dir: str, nickname: str) -> bool:
    """Returns true if the given nickname is a moderator
    """
    moderators_file: str = data_dir(base_dir) + '/moderators.txt'

    if not is_a_file(moderators_file):
        admin_name: str = get_config_param(base_dir, 'admin')
        if not admin_name:
            return False
        if admin_name == nickname:
            return True
        return False

    lines: list[str] = \
        load_string(moderators_file,
                    'EX: is_moderator unable to read ' + moderators_file)
    if lines is not None:
        lines = lines.split('\n')

    if not lines:
        admin_name: str = get_config_param(base_dir, 'admin')
        if not admin_name:
            return False
        if admin_name == nickname:
            return True
    for moderator in lines:
        moderator: str = moderator.strip('\n').strip('\r')
        if moderator == nickname:
            return True
    return False


def is_note_or_article(post_json_object: {}) -> bool:
    """Is the given post a Note or Article type?
    """
    post_obj = post_json_object
    if has_object_dict(post_json_object):
        post_obj = post_json_object['object']
    if not post_obj.get('type'):
        return False
    if not isinstance(post_obj['type'], str):
        return False
    if post_obj['type'] in ('Note', 'Article'):
        return True
    return False


def is_tombstone(post_json_object: {}) -> bool:
    """Is the given post a Tombstone Delete?
    """
    post_obj = post_json_object
    if has_object_dict(post_json_object):
        post_obj = post_json_object['object']
    if not post_obj.get('type'):
        return False
    if not isinstance(post_obj['type'], str):
        return False
    if post_obj['type'] == 'Tombstone':
        return True
    return False
