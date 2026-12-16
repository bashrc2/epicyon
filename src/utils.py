__filename__ = "utils.py"
__author__ = "Bob Mottram"
__license__ = "AGPL3+"
__version__ = "1.7.0"
__maintainer__ = "Bob Mottram"
__email__ = "bob@libreserver.org"
__status__ = "Production"
__module_group__ = "Core"
__accounts_data_path__ = None
__accounts_data_path_tests__ = False

import os
import re
import time
import shutil
import datetime
import json
import locale
import idna
import base64
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives import hashes
from src.followingCalendar import add_person_to_calendar
from src.unicodetext import standardize_text
from src.formats import get_image_extensions
from src.data import load_list
from src.data import save_string
from src.data import save_with_err
from src.data import prepend_string
from src.data import save_flag_file
from src.data import load_string
from src.data import append_string
from src.data import erase_file
from src.data import is_a_file
from src.data import is_a_dir
from src.data import makedir

VALID_HASHTAG_CHARS = \
    set('_0123456789' +
        'abcdefghijklmnopqrstuvwxyz' +
        'ABCDEFGHIJKLMNOPQRSTUVWXYZ' +
        '¡¿ÄäÀàÁáÂâÃãÅåǍǎĄąĂăÆæĀā' +
        'ÇçĆćĈĉČčĎđĐďðÈèÉéÊêËëĚěĘęĖėĒē' +
        'ĜĝĢģĞğĤĥÌìÍíÎîÏïıĪīĮįĴĵĶķ' +
        'ĹĺĻļŁłĽľĿŀÑñŃńŇňŅņÖöÒòÓóÔôÕõŐőØøŒœ' +
        'ŔŕŘřẞßŚśŜŝŞşŠšȘșŤťŢţÞþȚțÜüÙùÚúÛûŰűŨũŲųŮůŪū' +
        'ŴŵÝýŸÿŶŷŹźŽžŻż')

VALID_LABEL_CHARS = \
    set(' _0123456789' +
        'abcdefghijklmnopqrstuvwxyz' +
        'ABCDEFGHIJKLMNOPQRSTUVWXYZ' +
        '¡¿ÄäÀàÁáÂâÃãÅåǍǎĄąĂăÆæĀā' +
        'ÇçĆćĈĉČčĎđĐďðÈèÉéÊêËëĚěĘęĖėĒē' +
        'ĜĝĢģĞğĤĥÌìÍíÎîÏïıĪīĮįĴĵĶķ' +
        'ĹĺĻļŁłĽľĿŀÑñŃńŇňŅņÖöÒòÓóÔôÕõŐőØøŒœ' +
        'ŔŕŘřẞßŚśŜŝŞşŠšȘșŤťŢţÞþȚțÜüÙùÚúÛûŰűŨũŲųŮůŪū' +
        'ŴŵÝýŸÿŶŷŹźŽžŻż')

# posts containing these strings will always get screened out,
# both incoming and outgoing.
# Could include dubious clacks or admin dogwhistles
INVALID_CHARACTERS: list[str] = (
    '卐', '卍', '࿕', '࿖', '࿗', '࿘', 'ϟϟ', '🏳️‍🌈🚫', '⚡⚡', '​'
)

INVALID_ACTOR_URL_CHARACTERS: list[str] = (
    ' ', '​', '<', '>', '%', '{', '}', '|', '\\', '^', '`',
    '?', '#', '!', '$', '&', "'", '(', ')', '*', '+', ',',
    ';', '='
)


def is_account_dir(dir_name: str) -> bool:
    """Is the given directory an account within /accounts ?
    """
    if '@' not in dir_name:
        return False
    if 'inbox@' in dir_name or 'news@' in dir_name or 'Actor@' in dir_name:
        return False
    return True


def remove_zero_length_strings(text: str) -> str:
    """removes zero length strings from text
    """
    return text.replace('​', '')


def get_url_from_post(url_field: str | list) -> str:
    """Returns a url from a post object
    """
    if isinstance(url_field, str):
        return url_field
    if isinstance(url_field, list):
        for url_dict in url_field:
            if not isinstance(url_dict, dict):
                continue
            if 'href' not in url_dict:
                continue
            if 'mediaType' not in url_dict:
                continue
            if not isinstance(url_dict['href'], str):
                continue
            if not isinstance(url_dict['mediaType'], str):
                continue
            if url_dict['mediaType'] != 'text/html':
                continue
            if '://' not in url_dict['href']:
                continue
            return url_dict['href']
    return ''


def get_person_icon(person_json: {}) -> str:
    """Returns an icon url for an actor
    """
    if not person_json.get('icon'):
        return ''
    person_icon: list = person_json['icon']
    if isinstance(person_icon, list):
        # choose the first icon available
        person_icon = person_json['icon'][0]
    if isinstance(person_icon, dict):
        if person_icon.get('url'):
            url_str = get_url_from_post(person_icon['url'])
            if '.svg' not in url_str.lower():
                return remove_html(url_str)
    else:
        print('DEBUG: get_person_icon icon is not a dict ' +
              str(person_icon))
    return ''


def get_attributed_to(field: str | list | dict) -> str:
    """Returns the actor
    """
    if isinstance(field, str):
        return field
    if isinstance(field, list):
        for attrib in field:
            if not isinstance(attrib, dict):
                continue
            if not (attrib.get('type') and attrib.get('id')):
                continue
            if not (isinstance(attrib['type'], str) and
                    isinstance(attrib['id'], str)):
                continue
            if attrib['type'] == 'Person' and \
               resembles_url(attrib['id']):
                return attrib['id']
        if isinstance(field[0], str):
            return field[0]
    if isinstance(field, dict):
        if not (field.get('type') and field.get('id')):
            return None
        if not (isinstance(field['type'], str) and
                isinstance(field['id'], str)):
            return None
        potential_id: str = remove_id_ending(field['id'])
        if field['type'] == 'Person' and \
           resembles_url(potential_id):
            return potential_id
    return None


def remove_eol(line: str) -> str:
    """Removes line ending characters
    """
    return line.rstrip()


def text_in_file(text: str, filename: str,
                 case_sensitive: bool = True) -> bool:
    """is the given text in the given file?
    """
    if not case_sensitive:
        text = text.lower()

    content: str = \
        load_string(filename,
                    'EX: unable to find text in missing file ' + filename)
    if content:
        if not case_sensitive:
            content = content.lower()
        if text in content:
            return True
    return False


def local_actor_url(http_prefix: str, nickname: str, domain_full: str) -> str:
    """Returns the url for an actor on this instance
    """
    return http_prefix + '://' + domain_full + '/users/' + nickname


def get_actor_languages_list(actor_json: {}) -> []:
    """Returns a list containing languages used by the given actor
    """
    if not actor_json.get('attachment'):
        return []
    for property_value in actor_json['attachment']:
        if not isinstance(property_value, dict):
            print("WARN: actor attachment is not dict: " + str(property_value))
            continue
        name_value: str = None
        if property_value.get('name'):
            if isinstance(property_value['name'], str):
                name_value = property_value['name']
        elif property_value.get('schema:name'):
            if isinstance(property_value['schema:name'], str):
                name_value = property_value['schema:name']
        if not name_value:
            continue
        if not name_value.lower().startswith('languages'):
            continue
        if not property_value.get('type'):
            continue
        if not isinstance(property_value['type'], str):
            continue
        prop_value_name, _ = \
            get_attachment_property_value(property_value)
        if not prop_value_name:
            continue
        if not property_value['type'].endswith('PropertyValue'):
            continue
        if isinstance(property_value[prop_value_name], list):
            lang_list: list = property_value[prop_value_name]
            lang_list.sort()
            return lang_list
        if isinstance(property_value[prop_value_name], str):
            lang_str: str = property_value[prop_value_name]
            lang_list_temp: list[str] = []
            if ',' in lang_str:
                lang_list_temp = lang_str.split(',')
            elif ';' in lang_str:
                lang_list_temp = lang_str.split(';')
            elif '/' in lang_str:
                lang_list_temp = lang_str.split('/')
            elif '+' in lang_str:
                lang_list_temp = lang_str.split('+')
            elif ' ' in lang_str:
                lang_list_temp = lang_str.split(' ')
            else:
                return [lang_str]
            lang_list: list[str] = []
            for lang in lang_list_temp:
                lang = lang.strip()
                if lang not in lang_list:
                    lang_list.append(lang)
            lang_list.sort()
            return lang_list
    return []


def has_object_dict(post_json_object: {}) -> bool:
    """Returns true if the given post has an object dict
    """
    if post_json_object.get('object'):
        if isinstance(post_json_object['object'], dict):
            return True
    return False


def remove_markup_tag(html: str, tag: str) -> str:
    """Remove the given tag from the given html markup
    """
    if '<' + tag not in html and \
       '</' + tag not in html:
        return html

    section: list[str] = html.split('<' + tag)
    result: str = ''
    for text in section:
        if not result:
            if html.startswith('<' + tag) and '>' in text:
                result = text.split('>', 1)[1]
            else:
                result = text
            continue
        result += text.split('>', 1)[1]

    html: str = result
    section: list[str] = html.split('</' + tag)
    result: str = ''
    for text in section:
        if not result:
            if html.startswith('</' + tag) and '>' in text:
                result = text.split('>', 1)[1]
            else:
                result = text
            continue
        result += text.split('>', 1)[1]

    return result


def remove_header_tags(html: str) -> str:
    """Removes any header tags from the given html text
    """
    header_tags: list[str] = ('h1', 'h2', 'h3', 'h4', 'h5')
    for tag_str in header_tags:
        html = remove_markup_tag(html, tag_str)
    return html


def get_content_from_post(post_json_object: {}, system_language: str,
                          languages_understood: [],
                          content_type: str) -> str:
    """Returns the content from the post in the given language
    including searching for a matching entry within contentMap
    """
    this_post_json: dict = post_json_object
    if has_object_dict(post_json_object):
        # handle quote posts FEP-dd4b, where there is no content within object
        if (content_type != 'content' or
            ('content' in this_post_json['object'] or
             'contentUrl' in this_post_json['object'] or
             'contentMap' in this_post_json['object'])):
            this_post_json = post_json_object['object']
    map_dict: str = content_type + 'Map'
    has_contentmap_dict: bool = False
    if this_post_json.get(map_dict):
        if isinstance(this_post_json[map_dict], dict):
            has_contentmap_dict = True
    if not this_post_json.get(content_type) and \
       not has_contentmap_dict:
        return ''
    content: str = ''
    replacements: dict = {
        '&amp;': '&',
        '<u>': '',
        '</u>': ''
    }
    if has_contentmap_dict:
        if this_post_json[map_dict].get(system_language):
            sys_lang = this_post_json[map_dict][system_language]
            if isinstance(sys_lang, str):
                content = sys_lang
                content = remove_markup_tag(content, 'pre')
                content = replace_strings(content, replacements)
                return standardize_text(content)
        else:
            # is there a contentMap/summaryMap entry for one of
            # the understood languages?
            for lang in languages_understood:
                if not this_post_json[map_dict].get(lang):
                    continue
                map_lang: str = this_post_json[map_dict][lang]
                if not isinstance(map_lang, str):
                    continue
                content = map_lang
                content = remove_markup_tag(content, 'pre')
                content = replace_strings(content, replacements)
                return standardize_text(content)
    else:
        if isinstance(this_post_json[content_type], str):
            content = this_post_json[content_type]
            content = replace_strings(content, replacements)
            content = remove_markup_tag(content, 'pre')

    # https://codeberg.org/fediverse/fep/src/branch/main/fep/ae51/fep-ae51.md
    if not content:
        if this_post_json.get('contentUrl'):
            if isinstance(this_post_json['contentUrl'], str):
                content_url: str = this_post_json['contentUrl']
                if resembles_url(content_url):
                    content = content_url

    return standardize_text(content)


def get_language_from_post(post_json_object: {}, system_language: str,
                           languages_understood: [],
                           content_type: str) -> str:
    """Returns the content language from the post
    including searching for a matching entry within contentMap
    """
    this_post_json: dict = post_json_object
    if has_object_dict(post_json_object):
        this_post_json = post_json_object['object']
    if not this_post_json.get(content_type):
        return system_language
    map_dict: str = content_type + 'Map'
    if not this_post_json.get(map_dict):
        return system_language
    if not isinstance(this_post_json[map_dict], dict):
        return system_language
    if this_post_json[map_dict].get(system_language):
        sys_lang: str = this_post_json[map_dict][system_language]
        if isinstance(sys_lang, str):
            return system_language
    else:
        # is there a contentMap/summaryMap entry for one of
        # the understood languages?
        for lang in languages_understood:
            if this_post_json[map_dict].get(lang):
                return lang
    return system_language


def get_post_attachments(post_json_object: {}) -> []:
    """ Returns the list of attachments for a post
    """
    post_obj: dict = post_json_object
    if has_object_dict(post_json_object):
        post_obj = post_json_object['object']
    if not post_obj.get('attachment'):
        return []
    if isinstance(post_obj['attachment'], list):
        return post_obj['attachment']
    if isinstance(post_obj['attachment'], dict):
        return [post_obj['attachment']]
    return []


def get_media_descriptions_from_post(post_json_object: {}) -> str:
    """Returns all attached media descriptions as a single text.
    This is used for filtering
    """
    post_attachments: list[dict] = get_post_attachments(post_json_object)
    if not post_attachments:
        return ''
    descriptions: str = ''
    for attach in post_attachments:
        if not isinstance(attach, dict):
            print('WARN: attachment is not a dict ' + str(attach))
            continue
        if not attach.get('name'):
            continue
        descriptions += attach['name'] + ' '
        if attach.get('url'):
            descriptions += get_url_from_post(attach['url']) + ' '
    return descriptions.strip()


def _valid_summary(possible_summary: str) -> bool:
    """Returns true if the given summary field is valid
    """
    if not isinstance(possible_summary, str):
        return False
    if len(possible_summary) < 2:
        return False
    return True


def get_summary_from_post(post_json_object: {}, system_language: str,
                          languages_understood: []) -> str:
    """Returns the summary from the post in the given language
    including searching for a matching entry within summaryMap.
    """
    summary_str: str = \
        get_content_from_post(post_json_object, system_language,
                              languages_understood, 'summary')
    if not summary_str:
        # Also try the "name" field if summary is not available.
        # See https://codeberg.org/
        # fediverse/fep/src/branch/main/fep/b2b8/fep-b2b8.md
        obj: dict = post_json_object
        if has_object_dict(post_json_object):
            obj = post_json_object['object']
        if obj.get('type'):
            if isinstance(obj['type'], str):
                if obj['type'] == 'Article':
                    summary_str = \
                        get_content_from_post(post_json_object,
                                              system_language,
                                              languages_understood, 'name')
    if summary_str:
        summary_str = summary_str.strip()
        if not _valid_summary(summary_str):
            summary_str = ''
    return summary_str


def get_base_content_from_post(post_json_object: {},
                               system_language: str) -> str:
    """Returns the content from the post in the given language
    """
    this_post_json: dict = post_json_object
    if has_object_dict(post_json_object):
        # handle quote posts FEP-dd4b, where there is no content within object
        if 'content' in this_post_json['object'] or \
           'contentMap' in this_post_json['object']:
            this_post_json = post_json_object['object']
    if 'contentMap' in this_post_json:
        if isinstance(this_post_json['contentMap'], dict):
            if this_post_json['contentMap'].get(system_language):
                return this_post_json['contentMap'][system_language]
    if 'content' not in this_post_json:
        return ''
    return this_post_json['content']


def data_dir_testing(base_dir: str) -> None:
    """During unit tests __accounts_data_path__ should not be retained
    """
    global __accounts_data_path__
    global __accounts_data_path_tests__
    __accounts_data_path_tests__ = True
    __accounts_data_path__ = base_dir + '/accounts'
    print('Data directory is in testing mode')


def set_accounts_data_dir(base_dir: str, accounts_data_path: str) -> None:
    """Sets the directory used to store instance accounts data
    """
    if not accounts_data_path:
        return

    accounts_data_path_filename = base_dir + '/data_path.txt'
    if is_a_file(accounts_data_path_filename):
        # read the existing path
        path: str = load_string(accounts_data_path_filename,
                                'EX: unable to read ' +
                                accounts_data_path_filename)
        if path:
            if path.strip() == accounts_data_path:
                # path is already set, so avoid writing it again
                return

    save_string(accounts_data_path, accounts_data_path_filename,
                'EX: unable to write ' + accounts_data_path_filename)


def data_dir(base_dir: str) -> str:
    """Returns the directory where account data is stored
    """
    global __accounts_data_path__
    global __accounts_data_path_tests__
    if __accounts_data_path_tests__:
        __accounts_data_path__ = base_dir + '/accounts'
        return __accounts_data_path__

    if not __accounts_data_path__:
        # the default path for accounts data
        __accounts_data_path__ = base_dir + '/accounts'

        # is an alternative path set?
        accounts_data_path_filename: str = base_dir + '/data_path.txt'
        if is_a_file(accounts_data_path_filename):
            path: str = load_string(accounts_data_path_filename,
                                    'EX: unable to read ' +
                                    accounts_data_path_filename)
            if path:
                __accounts_data_path__ = path.strip()
                print('Accounts data path set to ' + __accounts_data_path__)

    return __accounts_data_path__


def acct_dir(base_dir: str, nickname: str, domain: str) -> str:
    """Returns the directory for an account on this instance
    """
    return data_dir(base_dir) + '/' + nickname + '@' + domain


def acct_handle_dir(base_dir: str, handle: str) -> str:
    """Returns the directory for an account on this instance
    """
    return data_dir(base_dir) + '/' + handle


def refresh_newswire(base_dir: str) -> None:
    """Causes the newswire to be updates after a change to user accounts
    """
    refresh_newswire_filename: str = data_dir(base_dir) + '/.refresh_newswire'
    if is_a_file(refresh_newswire_filename):
        return
    save_flag_file(refresh_newswire_filename,
                   'EX: refresh_newswire unable to write ' +
                   refresh_newswire_filename)


def get_sha_256(msg: str):
    """Returns a SHA256 hash of the given string
    """
    digest = hashes.Hash(hashes.SHA256(), backend=default_backend())
    digest.update(msg)
    return digest.finalize()


def get_sha_512(msg: str):
    """Returns a SHA512 hash of the given string
    """
    digest = hashes.Hash(hashes.SHA512(), backend=default_backend())
    digest.update(msg)
    return digest.finalize()


def local_network_host(host: str) -> bool:
    """Returns true if the given host is on the local network
    """
    if string_starts_with(host, ('localhost', '192.', '127.', '10.')):
        return True
    return False


def decoded_host(host: str) -> str:
    """Convert hostname to internationalized domain
    https://en.wikipedia.org/wiki/Internationalized_domain_name
    """
    if ':' not in host:
        # eg. mydomain:8000
        if not local_network_host(host):
            if not host.endswith('.onion') and \
               not host.endswith('.i2p') and \
               not is_yggdrasil_address(host):
                return idna.decode(host)
    return host


def get_locked_account(actor_json: {}) -> bool:
    """Returns whether the given account requires follower approval
    """
    if not actor_json.get('manuallyApprovesFollowers'):
        return False
    if actor_json['manuallyApprovesFollowers'] is True:
        return True
    return False


def has_users_path(path_str: str) -> bool:
    """Whether there is a /users/ path (or equivalent) in the given string
    """
    if not path_str:
        return False

    users_list: list[str] = get_user_paths()
    for users_str in users_list:
        if users_str in path_str:
            return True
    if '://' in path_str:
        domain: str = path_str.split('://')[1]
        if '/' in domain:
            domain = domain.split('/')[0]
        if '://' + domain + '/' not in path_str:
            return False
        nickname: str = path_str.split('://' + domain + '/')[1]
        if '/' in nickname or '.' in nickname or ':' in nickname:
            return False
        return True
    return False


def get_full_domain(domain: str, port: int) -> str:
    """Returns the full domain name, including port number
    """
    if not port:
        return domain
    if ':' in domain:
        return domain
    if port in (80, 443):
        return domain
    return domain + ':' + str(port)


def remove_html(content: str) -> str:
    """Removes html links from the given content.
    Used to ensure that profile descriptions don't contain dubious content
    """
    if '<' not in content:
        return content
    removing: bool = False
    replacements: dict = {
        '<a href': ' <a href',
        '<q>': '"',
        '</q>': '"',
        '</p>': '\n\n',
        '<br>': '\n'
    }
    content: str = replace_strings(content, replacements)
    result: str = ''
    for char in content:
        if char == '<':
            removing = True
        elif char == '>':
            removing = False
        elif not removing:
            result += char

    plain_text: str = result.replace('  ', ' ')

    # insert spaces after full stops
    str_len: int = len(plain_text)
    result: str = ''
    for i in range(str_len):
        result += plain_text[i]
        if plain_text[i] == '.' and i < str_len - 1:
            if plain_text[i + 1] >= 'A' and plain_text[i + 1] <= 'Z':
                result += ' '

    result = result.replace('  ', ' ').strip()
    return result


def content_is_single_url(content: str) -> bool:
    """Returns true of the content string only contains a web link
    """
    if '<a href=' in content:
        if not remove_html(content).strip():
            return True
    return False


def remove_style_within_html(content: str) -> str:
    """Removes style="something" within html post content.
    Used to ensure that styles
    """
    if '<' not in content:
        return content
    if ' style="' not in content:
        return content
    sections: list[str] = content.split(' style="')
    result: str = ''
    ctr: int = 0
    for section_text in sections:
        if ctr > 0:
            result += section_text.split('"', 1)[1]
        else:
            result = section_text
        ctr = 1
    return result


def first_paragraph_from_string(content: str) -> str:
    """Get the first paragraph from a blog post
    to be used as a summary in the newswire feed
    """
    if '<p>' not in content or '</p>' not in content:
        return remove_html(content)
    paragraph: str = content.split('<p>')[1]
    if '</p>' in paragraph:
        paragraph = paragraph.split('</p>')[0]
    return remove_html(paragraph)


def get_memorials(base_dir: str) -> str:
    """Returns the nicknames for memorial accounts
    """
    memorial_file: str = data_dir(base_dir) + '/memorial'
    if not is_a_file(memorial_file):
        return ''

    memorial_str: str = \
        load_string(memorial_file, 'EX: unable to read ' + memorial_file)
    if memorial_str is None:
        memorial_str = ''
    return memorial_str


def set_memorials(base_dir: str, domain: str, memorial_str) -> None:
    """Sets the nicknames for memorial accounts
    """
    # check that the accounts exist
    memorial_list: list[str] = memorial_str.split('\n')
    new_memorial_str: str = ''
    for memorial_item in memorial_list:
        memorial_nick = memorial_item.strip()
        check_dir = acct_dir(base_dir, memorial_nick, domain)
        if is_a_dir(check_dir):
            new_memorial_str += memorial_nick + '\n'
    memorial_str = new_memorial_str

    # save the accounts
    memorial_file: str = data_dir(base_dir) + '/memorial'
    save_string(memorial_str, memorial_file,
                'EX: unable to write ' + memorial_file)


def save_json(json_object: {}, filename: str) -> bool:
    """Saves json to a file
    """
    if not isinstance(json_object, dict):
        if not isinstance(json_object, list):
            print('EX: save_json object is not json ' + str(json_object))
            return False

    tries: int = 1
    savestr = json.dumps(json_object)
    while tries <= 5:
        success, errno = \
            save_with_err(savestr, filename,
                          'EX: save_json ' + str(tries) + ' ' +
                          str(filename) + ' [ex]')
        if success:
            return True
        if errno == 36:
            # filename too long
            break
        time.sleep(1)
        tries += 1
    return False


def _create_config(base_dir: str) -> None:
    """Creates a configuration file
    """
    config_filename: str = base_dir + '/config.json'
    if is_a_file(config_filename):
        return
    config_json: dict = {}
    save_json(config_json, config_filename)


def load_json(filename: str) -> {}:
    """Makes a few attempts to load a json formatted file
    """
    if '/Actor@' in filename:
        filename = filename.replace('/Actor@', '/inbox@')

    json_object = None
    data: str = load_string(filename,
                            'EX: load_json exception ' +
                            str(filename) + ' [ex]')
    if data is None:
        return json_object

    # check that something was loaded
    if not data:
        print('EX: load_json no data ' + str(filename))
        return json_object

    # convert to json
    try:
        json_object = json.loads(data)
    except BaseException as exc:
        print('EX: load_json exception ' + str(filename) + ' ' + str(exc))
    return json_object


def set_config_param(base_dir: str, variable_name: str,
                     variable_value) -> None:
    """Sets a configuration value
    """
    if not variable_name:
        return
    _create_config(base_dir)
    config_filename: str = base_dir + '/config.json'
    config_json: dict = {}
    if is_a_file(config_filename):
        config_json = load_json(config_filename)
        if config_json is None:
            config_json = {}
    variable_name: str = _convert_to_camel_case(variable_name)
    if not variable_name:
        return
    config_json[variable_name] = variable_value
    save_json(config_json, config_filename)


def get_config_param(base_dir: str, variable_name: str) -> str:
    """Gets a configuration value
    """
    _create_config(base_dir)
    config_filename: str = base_dir + '/config.json'
    config_json: dict = load_json(config_filename)
    if config_json:
        variable_name: str = _convert_to_camel_case(variable_name)
        if variable_name in config_json:
            return config_json[variable_name]
    return None


def get_followers_list(base_dir: str,
                       nickname: str, domain: str,
                       follow_file: str = 'following.txt') -> []:
    """Returns a list of followers for the given account
    """
    filename: str = acct_dir(base_dir, nickname, domain) + '/' + follow_file

    if not is_a_file(filename):
        return []

    lines: list[str] = \
        load_list(filename,
                  'EX: get_followers_list unable to read ' + filename)

    if lines:
        for i, _ in enumerate(lines):
            lines[i] = lines[i].strip()
        return lines
    return []


def get_mutuals_of_person(base_dir: str,
                          nickname: str, domain: str) -> []:
    """Returns the mutuals of a person
    i.e. accounts which they follow and which also follow back
    """
    followers: list[str] = \
        get_followers_list(base_dir, nickname, domain, 'followers.txt')
    following: list[str] = \
        get_followers_list(base_dir, nickname, domain, 'following.txt')
    mutuals: list[str] = []
    for handle in following:
        if handle in followers:
            mutuals.append(handle)
    return mutuals


def get_followers_of_person(base_dir: str,
                            nickname: str, domain: str,
                            follow_file: str = 'following.txt') -> []:
    """Returns a list containing the followers of the given person
    Used by the shared inbox to know who to send incoming mail to
    """
    followers: list[str] = []
    domain: str = remove_domain_port(domain)
    handle: str = nickname + '@' + domain
    handle_dir: str = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        return followers
    dir_str: str = data_dir(base_dir)
    for subdir, dirs, _ in os.walk(dir_str):
        for account in dirs:
            filename: str = os.path.join(subdir, account) + '/' + follow_file
            if account == handle or \
               string_starts_with(account, ('inbox@', 'Actor@', 'news@')):
                continue
            if not is_a_file(filename):
                continue
            following_list: list[str] = \
                load_list(filename,
                          'EX: get_followers_of_person unable to read ' +
                          filename + ' [ex]')
            if following_list is None:
                continue
            for following_handle in following_list:
                following_handle2 = remove_eol(following_handle)
                if following_handle2 != handle:
                    continue
                if account not in followers:
                    followers.append(account)
                break
        break
    return followers


def remove_id_ending(id_str: str) -> str:
    """Removes endings such as /activity and /undo
    """
    if id_str.endswith('/activity'):
        id_str: str = id_str[:-len('/activity')]
    elif id_str.endswith('/undo'):
        id_str: str = id_str[:-len('/undo')]
    elif id_str.endswith('/event'):
        id_str: str = id_str[:-len('/event')]
    elif id_str.endswith('/replies'):
        id_str: str = id_str[:-len('/replies')]
    elif id_str.endswith('/delete'):
        id_str: str = id_str[:-len('/delete')]
    elif id_str.endswith('/update'):
        id_str: str = id_str[:-len('/update')]
    if id_str.endswith('#Create'):
        id_str: str = id_str.split('#Create')[0]
    elif id_str.endswith('#delete'):
        id_str: str = id_str.split('#delete')[0]
    elif '#update' in id_str:
        id_str: str = id_str.split('#update')[0]
    elif '#moved' in id_str:
        id_str: str = id_str.split('#moved')[0]
    elif '#primary' in id_str:
        id_str: str = id_str.split('#primary')[0]
    elif '#reciprocal' in id_str:
        id_str: str = id_str.split('#reciprocal')[0]
    return id_str


def remove_hash_from_post_id(post_id: str) -> str:
    """Removes any has from a post id
    """
    if '#' not in post_id:
        return post_id
    return post_id.split('#')[0]


def get_protocol_prefixes() -> []:
    """Returns a list of valid prefixes
    """
    return ('https://', 'http://', 'ftp://',
            'dat://', 'i2p://', 'gnunet://',
            'ipfs://', 'ipns://',
            'hyper://', 'gemini://', 'gopher://')


def get_link_prefixes() -> []:
    """Returns a list of valid web link prefixes
    """
    return ('https://', 'http://', 'ftp://',
            'dat://', 'i2p://', 'gnunet://', 'payto://',
            'hyper://', 'gemini://', 'gopher://', 'briar:')


def load_json_onionify(filename: str, domain: str, onion_domain: str,
                       delay_sec: int = 2) -> {}:
    """Makes a few attempts to load a json formatted file
    This also converts the domain name to the onion domain
    """
    if '/Actor@' in filename:
        filename = filename.replace('/Actor@', '/inbox@')
    json_object = None
    tries: int = 0
    while tries < 5:
        data: str = load_string(filename,
                                'EX: load_json_onionify exception ' +
                                filename)
        if data is None:
            if delay_sec > 0:
                time.sleep(delay_sec)
            tries += 1
            continue
        if data:
            data = data.replace(domain, onion_domain)
            data = data.replace('https:', 'http:')
        json_object = json.loads(data)
        break
    return json_object


def evil_incarnate() -> []:
    """Hardcoded blocked domains
    """
    return ['fedilist.com', 'gab.com', 'gabfed.com', 'spinster.xyz']


def evil_nickname(sending_actor_nickname: str) -> bool:
    """sender nicknames which are automatically rejected
    """
    evil_nicks: list[str] = ['hitler']
    nickname_lower: str = sending_actor_nickname.lower()
    for nick in evil_nicks:
        if nick in nickname_lower:
            return True
    if nickname_lower == '1488':
        return True
    if nickname_lower.endswith('1488'):
        return True
    return False


def get_invalid_characters() -> []:
    """Returns the list of invalid characters
    """
    return INVALID_CHARACTERS


def contains_invalid_chars(test_str: str) -> bool:
    """Does the given string contain invalid characters?
    """
    for is_invalid in INVALID_CHARACTERS:
        if is_invalid in test_str:
            return True
    return False


def contains_invalid_actor_url_chars(url: str) -> bool:
    """Does the given actor url contain invalid characters?
    """
    for is_invalid in INVALID_ACTOR_URL_CHARACTERS:
        if is_invalid in url:
            return True

    return contains_invalid_chars(url)


def remove_invalid_chars(text: str) -> str:
    """Removes any invalid characters from a string
    """
    for is_invalid in INVALID_CHARACTERS:
        if is_invalid not in text:
            continue
        text = text.replace(is_invalid, '')
    return text


def create_person_dir(nickname: str, domain: str, base_dir: str,
                      dir_name: str) -> str:
    """Create a directory for a person
    """
    handle: str = nickname + '@' + domain
    handle_dir: str = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        makedir(handle_dir)
    box_dir: str = acct_handle_dir(base_dir, handle) + '/' + dir_name
    if not is_a_dir(box_dir):
        makedir(box_dir)
    return box_dir


def create_outbox_dir(nickname: str, domain: str, base_dir: str) -> str:
    """Create an outbox for a person
    """
    return create_person_dir(nickname, domain, base_dir, 'outbox')


def create_inbox_queue_dir(nickname: str, domain: str, base_dir: str) -> str:
    """Create an inbox queue and returns the feed filename and directory
    """
    return create_person_dir(nickname, domain, base_dir, 'queue')


def domain_permitted(domain: str, federation_list: []) -> bool:
    """Is the given domain permitted according to the federation list?
    """
    if not federation_list:
        return True
    domain = remove_domain_port(domain)
    if domain in federation_list:
        return True
    return False


def get_local_network_addresses() -> []:
    """Returns patterns for local network address detection
    """
    return ('localhost', '127.0.', '192.168', '10.0.')


def _is_dangerous_string_tag(content: str, allow_local_network_access: bool,
                             separators: [], invalid_strings: []) -> bool:
    """Returns true if the given string is dangerous
    """
    for separator_style in separators:
        start_char: str = separator_style[0]
        end_char: str = separator_style[1]
        if start_char not in content:
            continue
        if end_char not in content:
            continue
        content_sections: list[str] = content.split(start_char)
        invalid_partials = ()
        if not allow_local_network_access:
            invalid_partials: list[str] = get_local_network_addresses()
        for markup in content_sections:
            if end_char not in markup:
                continue
            markup: str = markup.split(end_char)[0].strip()
            for partial_match in invalid_partials:
                if partial_match in markup:
                    return True
            if ' ' not in markup:
                for bad_str in invalid_strings:
                    if not bad_str.endswith('-'):
                        if bad_str in markup:
                            return True
                    else:
                        if markup.startswith(bad_str):
                            return True
            else:
                for bad_str in invalid_strings:
                    if not bad_str.endswith('-'):
                        if bad_str + ' ' in markup:
                            return True
                    else:
                        if markup.startswith(bad_str):
                            return True
    return False


def _is_dangerous_string_simple(content: str, allow_local_network_access: bool,
                                separators: [], invalid_strings: []) -> bool:
    """Returns true if the given string is dangerous
    """
    for separator_style in separators:
        start_char: str = separator_style[0]
        end_char: str = separator_style[1]
        if start_char not in content:
            continue
        if end_char not in content:
            continue
        content_sections: list[str] = content.split(start_char)
        invalid_partials = ()
        if not allow_local_network_access:
            invalid_partials = get_local_network_addresses()
        for markup in content_sections:
            if end_char not in markup:
                continue
            markup: str = markup.split(end_char)[0].strip()
            for partial_match in invalid_partials:
                if partial_match in markup:
                    return True
            for bad_str in invalid_strings:
                if bad_str in markup:
                    return True
    return False


def html_tag_has_closing(tag_name: str, content: str) -> bool:
    """Does the given tag have opening and closing labels?
    """
    content_lower: str = content.lower()
    if '<' + tag_name not in content_lower:
        return True
    sections: list[str] = content_lower.split('<' + tag_name)
    ctr: int = 0
    end_tag: str = '</' + tag_name + '>'
    for section in sections:
        if ctr == 0:
            ctr += 1
            continue
        # check that an ending tag exists
        if end_tag not in section:
            return False
        if tag_name in ('code', 'pre'):
            # check that lines are not too long
            section = section.split(end_tag)[0]
            section = section.replace('<br>', '\n')
            code_lines = section.split('\n')
            for line in code_lines:
                if len(line) >= 60:
                    print('<code> or <pre> line too long')
                    return False
        ctr += 1
    return True


def dangerous_markup(content: str, allow_local_network_access: bool,
                     allow_tags: []) -> bool:
    """Returns true if the given content contains dangerous html markup
    """
    if '.svg' in content.lower():
        return True
    separators: list[list] = [['<', '>'], ['&lt;', '&gt;']]
    invalid_strings: list[str] = [
        'ampproject', 'googleapis', '_exec(', ' id=', ' name='
    ]
    if _is_dangerous_string_simple(content, allow_local_network_access,
                                   separators, invalid_strings):
        return True
    for closing_tag in ('code', 'pre'):
        if not html_tag_has_closing(closing_tag, content):
            return True
    invalid_strings: list[str] = [
        'script', 'noscript', 'canvas', 'style', 'abbr', 'input',
        'frame', 'iframe', 'html', 'body', 'hr', 'allow-popups',
        'allow-scripts', 'amp-', '?php', 'pre'
    ]
    for allowed in allow_tags:
        if allowed in invalid_strings:
            invalid_strings.remove(allowed)
    return _is_dangerous_string_tag(content, allow_local_network_access,
                                    separators, invalid_strings)


def dangerous_svg(content: str, allow_local_network_access: bool) -> bool:
    """Returns true if the given svg file content contains dangerous scripts
    """
    separators: list[list] = [['<', '>'], ['&lt;', '&gt;']]
    invalid_strings: list[str] = [
        'script'
    ]
    return _is_dangerous_string_tag(content, allow_local_network_access,
                                    separators, invalid_strings)


def _get_statuses_list() -> []:
    """Returns a list of statuses path strings
    """
    return ('/statuses/', '/objects/', '/honk/', '/p/', '/h/', '/api/posts/',
            '/fediverse/post/', '/note/', '/notes/', '/comment/', '/post/',
            '/item/', '/videos/', '/button/', '/x/', '/o/', '/posts/',
            '/items/', '/object/', '/r/', '/content/', '/federation/',
            '/elsewhere/', '/article/', '/activity/', '/blog/',
            '/app.bsky.feed.post/', '/?p=')


def contains_statuses(url: str) -> bool:
    """Whether the given url contains /statuses/
    """
    statuses_list: list[str] = _get_statuses_list()
    for status_str in statuses_list:
        if status_str in url:
            return True

    # wordpress-style blog post
    today = datetime.date.today()
    if '/' + str(today.year) + '/' in url or \
       '/' + str(today.year - 1) + '/' in url:
        return True
    return False


def get_actor_from_post_id(post_id: str) -> str:
    """Returns an actor url from a post id containing /statuses/ or equivalent
    eg. https://somedomain/users/nick/statuses/123 becomes
    https://somedomain/users/nick
    """
    actor: str = post_id
    statuses_list: list[str] = _get_statuses_list()
    pixelfed_style_statuses: list[str] = ['/p/']
    for status_str in statuses_list:
        if status_str not in actor:
            continue
        if status_str in pixelfed_style_statuses:
            # pixelfed style post id
            nick: str = actor.split(status_str)[1]
            if '/' in nick:
                nick = nick.split('/')[0]
            actor = actor.split(status_str)[0] + '/users/' + nick
            break
        if has_users_path(actor):
            actor = actor.split(status_str)[0]
            break
    return actor


def get_display_name(base_dir: str, actor: str, person_cache: {}) -> str:
    """Returns the display name for the given actor
    """
    actor = get_actor_from_post_id(actor)
    name_found = None
    if person_cache.get(actor):
        if person_cache[actor].get('actor'):
            if person_cache[actor]['actor'].get('name'):
                if isinstance(person_cache[actor]['actor']['name'], str):
                    name_found = person_cache[actor]['actor']['name']
    # Try to obtain from the cached actors
    cached_actor_filename: str = \
        base_dir + '/cache/actors/' + (actor.replace('/', '#')) + '.json'
    if is_a_file(cached_actor_filename):
        actor_json = load_json(cached_actor_filename)
        if actor_json:
            if actor_json.get('name'):
                if isinstance(actor_json['name'], str):
                    name_found = actor_json['name']
    if name_found:
        if dangerous_markup(name_found, False, []):
            name_found = "*ADVERSARY*"
        return standardize_text(name_found)
    return None


def get_actor_type(base_dir: str, actor: str, person_cache: {}) -> str:
    """Returns the type of actor
    """
    actor = get_actor_from_post_id(actor)
    if person_cache.get(actor):
        if person_cache[actor].get('actor'):
            if person_cache[actor]['actor'].get('type'):
                if isinstance(person_cache[actor]['actor']['type'], str):
                    return person_cache[actor]['actor']['type']
    # Try to obtain from the cached actors
    cached_actor_filename: str = \
        base_dir + '/cache/actors/' + (actor.replace('/', '#')) + '.json'
    if is_a_file(cached_actor_filename):
        actor_json = load_json(cached_actor_filename)
        if actor_json:
            if actor_json.get('type'):
                if isinstance(actor_json['type'], str):
                    return actor_json['type']
    return ''


def display_name_is_emoji(display_name: str) -> bool:
    """Returns true if the given display name is an emoji
    """
    if ' ' in display_name:
        words: list[str] = display_name.split(' ')
        for wrd in words:
            if not wrd.startswith(':'):
                return False
            if not wrd.endswith(':'):
                return False
        return True
    if len(display_name) < 2:
        return False
    if not display_name.startswith(':'):
        return False
    if not display_name.endswith(':'):
        return False
    return True


def _gender_from_string(translate: {}, text: str) -> str:
    """Given some text, does it contain a gender description?
    """
    gender = None
    if not text:
        return None
    text_orig: str = text
    text = text.lower()
    if translate['He/Him'].lower() in text or \
       translate['boy'].lower() in text:
        gender = 'He/Him'
    elif (translate['She/Her'].lower() in text or
          translate['girl'].lower() in text):
        gender = 'She/Her'
    elif 'him' in text or 'male' in text:
        gender = 'He/Him'
    elif 'her' in text or 'she' in text or \
         'fem' in text or 'woman' in text:
        gender = 'She/Her'
    elif 'man' in text or 'He' in text_orig:
        gender = 'He/Him'
    return gender


def get_gender_from_bio(base_dir: str, actor: str, person_cache: {},
                        translate: {}) -> str:
    """Tries to ascertain gender from bio description
    This is for use by text-to-speech for pitch setting
    """
    default_gender: str = 'They/Them'
    actor = get_actor_from_post_id(actor)
    if not person_cache.get(actor):
        return default_gender
    bio_found: str = None
    if translate:
        pronoun_str: str = translate['pronoun'].lower()
    else:
        pronoun_str: str = 'pronoun'
    actor_json: dict = None
    if person_cache[actor].get('actor'):
        actor_json = person_cache[actor]['actor']
    else:
        # Try to obtain from the cached actors
        cached_actor_filename: str = \
            base_dir + '/cache/actors/' + (actor.replace('/', '#')) + '.json'
        if is_a_file(cached_actor_filename):
            actor_json: dict = load_json(cached_actor_filename)
    if not actor_json:
        return default_gender
    # is gender defined as a profile tag?
    if actor_json.get('attachment'):
        tags_list: list[dict] = actor_json['attachment']
        if isinstance(tags_list, list):
            # look for a gender field name
            for tag in tags_list:
                if not isinstance(tag, dict):
                    continue
                name_value: str = None
                if tag.get('name'):
                    if isinstance(tag['name'], str):
                        name_value = tag['name']
                if tag.get('schema:name'):
                    if isinstance(tag['schema:name'], str):
                        name_value = tag['schema:name']
                if not name_value:
                    continue
                prop_value_name, _ = get_attachment_property_value(tag)
                if not prop_value_name:
                    continue
                if name_value.lower() == \
                   translate['gender'].lower():
                    bio_found = tag[prop_value_name]
                    break
                if name_value.lower().startswith(pronoun_str):
                    bio_found = tag[prop_value_name]
                    break
            # the field name could be anything,
            # just look at the value
            if not bio_found:
                for tag in tags_list:
                    if not isinstance(tag, dict):
                        continue
                    if not tag.get('name') and not tag.get('schema:name'):
                        continue
                    prop_value_name, _ = get_attachment_property_value(tag)
                    if not prop_value_name:
                        continue
                    gender = \
                        _gender_from_string(translate, tag[prop_value_name])
                    if gender:
                        return gender
    # if not then use the bio
    if not bio_found and actor_json.get('summary'):
        bio_found = actor_json['summary']
    if not bio_found:
        return default_gender
    gender = _gender_from_string(translate, bio_found)
    if not gender:
        gender = default_gender
    return gender


def _remove_did_prefix(nickname: str) -> str:
    """Removes decentralized ID (DID) prefix from a nickname
    """
    return nickname.replace('did:plc:', '')


def _tidy_nickname(nickname: str) -> str:
    """Cleans up a nickname
    """
    nickname = _remove_did_prefix(nickname)
    if ':' in nickname:
        nickname = nickname.split(':')[0]
    if nickname.startswith('?') and '=' in nickname:
        nickname = nickname.split('=')[1]
    return nickname


def get_nickname_from_actor(actor: str) -> str:
    """Returns the nickname from an actor url
    """
    if actor.startswith('@'):
        actor = actor[1:]

    # handle brid.gy urls
    actor = actor.replace('at://did:', 'did:')

    users_paths: list[str] = get_user_paths()
    for possible_path in users_paths:
        if possible_path not in actor:
            continue
        nick_str: str = actor.split(possible_path)[1].replace('@', '')
        if '/' not in nick_str:
            nick_str = _remove_did_prefix(nick_str)
            return _tidy_nickname(nick_str)
        nick_str = nick_str.split('/')[0]
        return _tidy_nickname(nick_str)
    if '/@/' not in actor:
        if '/@' in actor:
            # https://domain/@nick
            nick_str: str = actor.split('/@')[1]
            if '/' in nick_str:
                nick_str = nick_str.split('/')[0]
            return _tidy_nickname(nick_str)
        if '@' in actor:
            nick_str: str = actor.split('@')[0]
            return _tidy_nickname(nick_str)
    if '://' in actor:
        domain: str = actor.split('://')[1]
        if '/' in domain:
            domain = domain.split('/')[0]
        if '://' + domain + '/' not in actor:
            return None
        nick_str: str = actor.split('://' + domain + '/')[1]
        if '/' in nick_str or '.' in nick_str:
            return None
        return _tidy_nickname(nick_str)
    return None


def get_user_paths() -> []:
    """Returns possible user paths
    e.g. /users/nickname, /channel/nickname
    """
    return ('/users/', '/profile/', '/accounts/', '/channel/',
            '/federation/u/', '/u/', '/c/', '/m/', '/a/',
            '/video-channels/', '/nieuws/author/', '/author/',
            '/federation/user/', '/.ghost/activitypub/users/',
            '/activitypub/', '/actors/', '/snac/', '/@/', '/~/',
            '/fediverse/blog/', '/user/', '/@', '/api/collections/',
            '/feed/', '/actor/', '/ap/', '/ap/users/', '/fedi/')


def get_group_paths() -> []:
    """Returns possible group paths
    e.g. https://lemmy/c/groupname
    """
    return ['/c/', '/video-channels/', '/m/']


def get_domain_from_actor(actor: str) -> (str, int):
    """Returns the domain name from an actor url
    """
    if actor.startswith('@'):
        actor = actor[1:]
    port = None
    prefixes: list[str] = get_protocol_prefixes()
    users_paths: list[str] = get_user_paths()
    for possible_path in users_paths:
        if possible_path not in actor:
            continue
        domain: str = actor.split(possible_path)[0]
        for prefix in prefixes:
            domain = domain.replace(prefix, '')
        break
    if '/@' in actor and '/@/' not in actor:
        domain: str = actor.split('/@')[0]
        for prefix in prefixes:
            domain = domain.replace(prefix, '')
    elif '@' in actor and '/@/' not in actor:
        domain: str = actor.split('@')[1].strip()
    else:
        domain: str = actor
        for prefix in prefixes:
            domain = domain.replace(prefix, '')
        if '/' in actor:
            domain = domain.split('/')[0]
    if '<' in domain:
        # handle domain with handle appended
        # https://domain<user@domain>
        domain: str = domain.split('<')[0]
    if ':' in domain:
        port: int = get_port_from_domain(domain)
        domain: str = remove_domain_port(domain)
    return domain, port


def _set_default_pet_name(base_dir: str, nickname: str, domain: str,
                          follow_nickname: str, follow_domain: str) -> None:
    """Sets a default petname
    This helps especially when using onion or i2p address
    """
    domain: str = remove_domain_port(domain)
    user_path: str = acct_dir(base_dir, nickname, domain)
    petnames_filename: str = user_path + '/petnames.txt'

    petname_lookup_entry: str = follow_nickname + ' ' + \
        follow_nickname + '@' + follow_domain + '\n'
    if not is_a_file(petnames_filename):
        # if there is no existing petnames lookup file
        save_string(petname_lookup_entry, petnames_filename,
                    'EX: _set_default_pet_name unable to write ' +
                    petnames_filename)
        return

    petnames_str: str = \
        load_string(petnames_filename,
                    'EX: _set_default_pet_name unable to read 1 ' +
                    petnames_filename)
    if petnames_str:
        petnames_list = petnames_str.split('\n')
        for pet in petnames_list:
            if pet.startswith(follow_nickname + ' '):
                # petname already exists
                return
    # petname doesn't already exist
    append_string(petname_lookup_entry, petnames_filename,
                  'EX: _set_default_pet_name unable to read 2 ' +
                  petnames_filename)


def follow_person(base_dir: str, nickname: str, domain: str,
                  follow_nickname: str, follow_domain: str,
                  federation_list: [], debug: bool,
                  group_account: bool,
                  follow_file: str) -> bool:
    """Adds a person to the follow list
    """
    follow_domain_str_lower1: str = follow_domain.lower()
    follow_domain_str_lower: str = remove_eol(follow_domain_str_lower1)
    if not domain_permitted(follow_domain_str_lower,
                            federation_list):
        if debug:
            print('DEBUG: follow of domain ' +
                  follow_domain + ' not permitted')
        return False
    if debug:
        print('DEBUG: follow of domain ' + follow_domain)

    if ':' in domain:
        domain_only: str = remove_domain_port(domain)
        handle: str = nickname + '@' + domain_only
    else:
        handle: str = nickname + '@' + domain

    handle_dir: str = acct_handle_dir(base_dir, handle)
    if not is_a_dir(handle_dir):
        print('WARN: account for ' + handle + ' does not exist')
        return False

    if ':' in follow_domain:
        follow_domain_only: str = remove_domain_port(follow_domain)
        handle_to_follow: str = follow_nickname + '@' + follow_domain_only
    else:
        handle_to_follow: str = follow_nickname + '@' + follow_domain

    if group_account:
        handle_to_follow = '!' + handle_to_follow

    # was this person previously unfollowed?
    unfollowed_filename: str = \
        acct_handle_dir(base_dir, handle) + '/unfollowed.txt'
    if is_a_file(unfollowed_filename):
        if text_in_file(handle_to_follow, unfollowed_filename):
            # remove them from the unfollowed file
            new_lines: str = ''
            lines: list[str] = \
                load_list(unfollowed_filename,
                          'EX: follow_person unable to read ' +
                          unfollowed_filename)
            if lines is not None:
                for line in lines:
                    if handle_to_follow not in line:
                        new_lines += line
                save_string(new_lines, unfollowed_filename,
                            'EX: follow_person unable to write ' +
                            unfollowed_filename)

    dir_str: str = data_dir(base_dir)
    if not is_a_dir(dir_str):
        makedir(dir_str)
    handle_to_follow = follow_nickname + '@' + follow_domain
    if group_account:
        handle_to_follow = '!' + handle_to_follow
    filename = acct_handle_dir(base_dir, handle) + '/' + follow_file
    if is_a_file(filename):
        if text_in_file(handle_to_follow, filename):
            if debug:
                print('DEBUG: follow already exists')
            return True
        # prepend to follow file
        if prepend_string(handle_to_follow, filename,
                          'EX: Failed to write entry to follow file ' +
                          filename + ' [ex]'):
            print('DEBUG: follow added')
    else:
        # first follow
        if debug:
            print('DEBUG: ' + handle +
                  ' creating new following file to follow ' +
                  handle_to_follow +
                  ', filename is ' + filename)
        save_string(handle_to_follow + '\n', filename,
                    'EX: follow_person unable to write ' + filename)

    if follow_file.endswith('following.txt'):
        # Default to adding new follows to the calendar.
        # Possibly this could be made optional
        # if following a person add them to the list of
        # calendar follows
        print('DEBUG: adding ' +
              follow_nickname + '@' + follow_domain + ' to calendar of ' +
              nickname + '@' + domain)
        add_person_to_calendar(base_dir, nickname, domain,
                               follow_nickname, follow_domain,
                               handle_to_follow)
        # add a default petname
        _set_default_pet_name(base_dir, nickname, domain,
                              follow_nickname, follow_domain)
    return True


def votes_on_newswire_item(status: []) -> int:
    """Returns the number of votes on a newswire item
    """
    total_votes: int = 0
    for line in status:
        if 'vote:' in line:
            total_votes += 1
    return total_votes


def locate_news_votes(base_dir: str, domain: str,
                      post_url: str) -> str:
    """Returns the votes filename for a news post
    within the news user account
    """
    post_url1: str = post_url.strip()
    post_url = remove_eol(post_url1)

    # if this post in the shared inbox?
    post_url = remove_id_ending(post_url.strip()).replace('/', '#')

    if post_url.endswith('.json'):
        post_url = post_url + '.votes'
    else:
        post_url = post_url + '.json.votes'

    account_dir: str = data_dir(base_dir) + '/news@' + domain + '/'
    post_filename: str = account_dir + 'outbox/' + post_url
    if is_a_file(post_filename):
        return post_filename

    return None


def locate_post(base_dir: str, nickname: str, domain: str,
                post_url: str, replies: bool = False) -> str:
    """Returns the filename for the given status post url
    """
    if not replies:
        extension: str = 'json'
    else:
        extension: str = 'replies'

    # if this post in the shared inbox?
    post_url: str = remove_id_ending(post_url.strip()).replace('/', '#')

    # add the extension
    post_url = post_url + '.' + extension

    # search boxes
    boxes: list[str] = ('inbox', 'outbox', 'tlblogs')
    account_dir: str = acct_dir(base_dir, nickname, domain) + '/'
    for box_name in boxes:
        post_filename: str = account_dir + box_name + '/' + post_url
        if is_a_file(post_filename):
            return post_filename

    # check news posts
    account_dir = data_dir(base_dir) + '/news' + '@' + domain + '/'
    post_filename: str = account_dir + 'outbox/' + post_url
    if is_a_file(post_filename):
        return post_filename

    # is it in the announce cache?
    post_filename = base_dir + '/cache/announce/' + nickname + '/' + post_url
    if is_a_file(post_filename):
        return post_filename

    # print('WARN: unable to locate ' + nickname + ' ' + post_url)
    return None


def get_reply_interval_hours(base_dir: str, nickname: str, domain: str,
                             default_reply_interval_hrs: int) -> int:
    """Returns the reply interval for the given account.
    The reply interval is the number of hours after a post being made
    during which replies are allowed
    """
    reply_interval_filename: str = \
        acct_dir(base_dir, nickname, domain) + '/.reply_interval_hours'
    if is_a_file(reply_interval_filename):
        hours_str: str = \
            load_string(reply_interval_filename,
                        'EX: get_reply_interval_hours unable to read ' +
                        reply_interval_filename)
        if hours_str:
            if hours_str.isdigit():
                return int(hours_str)
    return default_reply_interval_hrs


def set_reply_interval_hours(base_dir: str, nickname: str, domain: str,
                             reply_interval_hours: int) -> bool:
    """Sets the reply interval for the given account.
    The reply interval is the number of hours after a post being made
    during which replies are allowed
    """
    reply_interval_filename: str = \
        acct_dir(base_dir, nickname, domain) + '/.reply_interval_hours'
    text: str = str(reply_interval_hours)
    if save_string(text, reply_interval_filename,
                   'EX: set_reply_interval_hours ' +
                   'unable to save reply interval ' +
                   str(reply_interval_filename) + ' ' +
                   str(reply_interval_hours)):
        return True
    return False


def _remove_attachment(base_dir: str, http_prefix: str,
                       nickname: str, domain: str, post_json: {}) -> None:
    """Removes media files for an attachment
    """
    post_attachments: list[dict] = get_post_attachments(post_json)
    if not post_attachments:
        return
    if not post_attachments[0].get('url'):
        return
    attachment_url: str = get_url_from_post(post_attachments[0]['url'])
    if not attachment_url:
        return
    attachment_url = remove_html(attachment_url)

    # remove the media
    media_filename: str = base_dir + '/' + \
        attachment_url.replace(http_prefix + '://' + domain + '/', '')
    if is_a_file(media_filename):
        ex_text = \
            'EX: _remove_attachment unable to delete media file ' + \
            str(media_filename)
        erase_file(media_filename, ex_text)

    # remove from the log file
    account_dir: str = acct_dir(base_dir, nickname, domain)
    account_media_log_filename: str = account_dir + '/media_log.txt'
    if is_a_file(account_media_log_filename):
        search_filename: str = media_filename.replace(base_dir, '')
        media_log_text: str = \
            load_string(account_media_log_filename,
                        'EX: _remove unable to read media log for ' + nickname)
        if media_log_text is None:
            media_log_text: str = ''
        if search_filename + '\n' in media_log_text:
            media_log_text = media_log_text.replace(search_filename + '\n', '')
            save_string(media_log_text, account_media_log_filename,
                        'EX: unable to write media log after removal for ' +
                        nickname)

    # remove the transcript
    if is_a_file(media_filename + '.vtt'):
        ex_text = \
            'EX: _remove_attachment unable to delete media transcript ' + \
            str(media_filename) + '.vtt'
        erase_file(media_filename + '.vtt', ex_text)

    # remove the etag
    etag_filename: str = media_filename + '.etag'
    if is_a_file(etag_filename):
        ex_text = \
            'EX: _remove_attachment unable to delete etag file ' + \
            str(etag_filename)
        erase_file(etag_filename, ex_text)
    post_json['attachment']: list[dict] = []


def remove_post_from_index(post_url: str, debug: bool,
                           index_file: str) -> None:
    """Removes a url from a box index
    """
    if not is_a_file(index_file):
        return
    post_id: str = remove_id_ending(post_url).strip("\n").strip("\r")
    if not text_in_file(post_id, index_file):
        return
    lines: list[str] = \
        load_list(index_file,
                  'EX: remove_post_from_index unable to read ' +
                  index_file + ' [ex]')

    if not lines:
        return

    new_index: str = ''
    removed: bool = False
    for line in lines:
        if line.strip("\n").strip("\r") != post_id:
            new_index += line
            continue
        removed = True
        if debug:
            print('DEBUG: removed ' + post_id +
                  ' from index ' + index_file)
    if removed:
        save_string(new_index, index_file,
                    'EX: remove_post_from_index unable to write ' +
                    index_file + ' [ex]')


def remove_moderation_post_from_index(base_dir: str, post_url: str,
                                      debug: bool) -> None:
    """Removes a url from the moderation index
    """
    moderation_index_file: str = data_dir(base_dir) + '/moderation.txt'
    remove_post_from_index(post_url, debug, moderation_index_file)


def _is_reply_to_blog_post(base_dir: str, nickname: str, domain: str,
                           post_json_object: str) -> bool:
    """Is the given post a reply to a blog post?
    """
    if not has_object_dict(post_json_object):
        return False
    reply_id: str = get_reply_to(post_json_object['object'])
    if not reply_id:
        return False
    if not isinstance(reply_id, str):
        return False
    blogs_index_filename: str = \
        acct_dir(base_dir, nickname, domain) + '/tlblogs.index'
    if not is_a_file(blogs_index_filename):
        return False
    post_id: str = remove_id_ending(reply_id)
    post_id = post_id.replace('/', '#')
    if text_in_file(post_id, blogs_index_filename):
        return True
    return False


def _delete_post_remove_replies(base_dir: str, nickname: str, domain: str,
                                http_prefix: str, post_filename: str,
                                recent_posts_cache: {}, debug: bool,
                                manual: bool) -> None:
    """Removes replies when deleting a post
    """
    replies_filename: str = post_filename.replace('.json', '.replies')
    if not is_a_file(replies_filename):
        return
    if debug:
        print('DEBUG: removing replies to ' + post_filename)
    replies_list: list[str] = \
        load_list(replies_filename,
                  'EX: _delete_post_remove_replies unable to read ' +
                  replies_filename)
    if replies_list is not None:
        for reply_id in replies_list:
            reply_id_str: str = reply_id.replace('\n', '').replace('\r', '')
            reply_file: str = \
                locate_post(base_dir, nickname, domain, reply_id_str)
            if not reply_file:
                continue
            if not is_a_file(reply_file):
                continue
            delete_post(base_dir, http_prefix,
                        nickname, domain, reply_file, debug,
                        recent_posts_cache, manual)
    # remove the replies file
    ex_text = \
        'EX: _delete_post_remove_replies ' + \
        'unable to delete replies file ' + str(replies_filename)
    erase_file(replies_filename, ex_text)


def _is_bookmarked(base_dir: str, nickname: str, domain: str,
                   post_filename: str) -> bool:
    """Returns True if the given post is bookmarked
    """
    bookmarks_index_filename: str = \
        acct_dir(base_dir, nickname, domain) + '/bookmarks.index'
    if is_a_file(bookmarks_index_filename):
        bookmark_index: str = post_filename.split('/')[-1] + '\n'
        if text_in_file(bookmark_index, bookmarks_index_filename):
            return True
    return False


def remove_post_from_cache(post_json_object: {},
                           recent_posts_cache: {}) -> None:
    """ if the post exists in the recent posts cache then remove it
    """
    if not recent_posts_cache:
        return

    if not post_json_object.get('id'):
        return

    if not recent_posts_cache.get('index'):
        return

    post_id: str = post_json_object['id']
    if '#' in post_id:
        post_id = post_id.split('#', 1)[0]
    post_id = remove_id_ending(post_id).replace('/', '#')
    if post_id not in recent_posts_cache['index']:
        return

    if recent_posts_cache.get('index'):
        if post_id in recent_posts_cache['index']:
            recent_posts_cache['index'].remove(post_id)

    if recent_posts_cache.get('json'):
        if recent_posts_cache['json'].get(post_id):
            del recent_posts_cache['json'][post_id]

    if recent_posts_cache.get('html'):
        if recent_posts_cache['html'].get(post_id):
            del recent_posts_cache['html'][post_id]


def delete_cached_html(base_dir: str, nickname: str, domain: str,
                       post_json_object: {}) -> None:
    """Removes cached html file for the given post
    """
    cached_post_filename: str = \
        get_cached_post_filename(base_dir, nickname, domain, post_json_object)
    if not cached_post_filename:
        return
    if is_a_file(cached_post_filename):
        ex_text = \
            'EX: delete_cached_html unable to delete cached post file ' + \
            str(cached_post_filename)
        erase_file(cached_post_filename, ex_text)

    cached_post_filename = cached_post_filename.replace('.html', '.ssml')
    if is_a_file(cached_post_filename):
        ex_text = \
            'EX: ' + \
            'delete_cached_html unable to delete cached ssml post file ' + \
            str(cached_post_filename)
        erase_file(cached_post_filename, ex_text)

    cached_post_filename = \
        cached_post_filename.replace('/postcache/', '/outbox/')
    if is_a_file(cached_post_filename):
        ex_text = \
            'EX: delete_cached_html ' + \
            'unable to delete cached outbox ssml post file ' + \
            str(cached_post_filename)
        erase_file(cached_post_filename, ex_text)


def _remove_post_id_from_tag_index(tag_index_filename: str,
                                   post_id: str) -> None:
    """Remove post_id from the tag index file
    """
    lines: list[str] = \
        load_list(tag_index_filename,
                  'EX: _remove_post_id_from_tag_index unable to read ' +
                  tag_index_filename)
    if not lines:
        return
    newlines: str = ''
    for file_line in lines:
        if post_id in file_line:
            # skip over the deleted post
            continue
        newlines += file_line
    if not newlines.strip():
        # if there are no lines then remove the hashtag file
        ex_text = 'EX: _remove_post_id_from_tag_index ' + \
            'unable to delete tag index ' + str(tag_index_filename)
        erase_file(tag_index_filename, ex_text)
    else:
        # write the new hashtag index without the given post in it
        save_string(newlines, tag_index_filename,
                    'EX: _remove_post_id_from_tag_index unable to write ' +
                    tag_index_filename)


def _remove_post_id_from_label_index(labels_index_filename: str,
                                     post_id: str) -> None:
    """Remove post_id from the label index file
    """
    lines: list[str] = \
        load_list(labels_index_filename,
                  'EX: _remove_post_id_from_label_index unable to read ' +
                  labels_index_filename)
    if not lines:
        return
    newlines: str = ''
    for file_line in lines:
        if post_id in file_line:
            # skip over the deleted post
            continue
        newlines += file_line
    if not newlines.strip():
        # if there are no lines then remove the hashtag file
        ex_text = 'EX: _remove_post_id_from_label_index ' + \
            'unable to delete label index ' + str(labels_index_filename)
        erase_file(labels_index_filename, ex_text)
    else:
        # write the new label index without the given post in it
        save_string(newlines, labels_index_filename,
                    'EX: _remove_post_id_from_label_index unable to write ' +
                    labels_index_filename)


def _delete_hashtags_on_post(base_dir: str, post_json_object: {}) -> None:
    """Removes hashtags when a post is deleted
    """
    remove_hashtag_index: bool = False
    if has_object_dict(post_json_object):
        if post_json_object['object'].get('content'):
            if '#' in post_json_object['object']['content']:
                remove_hashtag_index = True

    if not remove_hashtag_index:
        return

    if not post_json_object['object'].get('id') or \
       not post_json_object['object'].get('tag'):
        return

    # get the id of the post
    post_id: str = remove_id_ending(post_json_object['object']['id'])
    for tag in post_json_object['object']['tag']:
        if not tag.get('type'):
            continue
        if tag['type'] != 'Hashtag':
            continue
        if not tag.get('name'):
            continue
        # find the index file for this tag
        tag_map_filename: str = \
            base_dir + '/tagmaps/' + tag['name'][1:] + '.txt'
        if is_a_file(tag_map_filename):
            _remove_post_id_from_tag_index(tag_map_filename, post_id)
        # find the index file for this tag
        tag_index_filename: str = \
            base_dir + '/tags/' + tag['name'][1:] + '.txt'
        if is_a_file(tag_index_filename):
            _remove_post_id_from_tag_index(tag_index_filename, post_id)


def _delete_labels_on_post(base_dir: str, post_json_object: {}) -> None:
    """Removes labels when a post is deleted
    """
    tags_list: list[dict] = []
    obj: dict = post_json_object
    if has_object_dict(post_json_object):
        obj = post_json_object['object']
    if 'tag' in obj:
        if isinstance(obj['tag'], list):
            tags_list = obj['tag']
    if not tags_list:
        return
    if not obj.get('id'):
        return
    labels: list[str] = []
    for tag_dict in tags_list:
        if not isinstance(tag_dict, dict):
            continue
        if 'type' not in tag_dict or 'name' not in tag_dict:
            continue
        if 'value' not in tag_dict and 'href' not in tag_dict:
            continue
        if not isinstance(tag_dict['type'], str):
            continue
        if not isinstance(tag_dict['name'], str):
            continue
        if tag_dict['type'] == 'PropertyValue' and \
           'value' in tag_dict:
            if not isinstance(tag_dict['value'], str):
                continue
            if tag_dict['name'] == 'Labels':
                if ',' in tag_dict['value']:
                    labels_list = tag_dict['value'].split(',')
                else:
                    labels_list = tag_dict['value'].split('/')
                for label_str in labels_list:
                    label_str = label_str.strip()
                    label_str = remove_html(label_str)
                    if label_str:
                        if label_str not in labels:
                            labels.append(label_str)
            elif tag_dict['name'] == 'Label':
                label_str = tag_dict['value'].strip()
                label_str = remove_html(label_str)
                if label_str:
                    if 'href' in tag_dict:
                        if isinstance(tag_dict['href'], str):
                            if resembles_url(tag_dict['href']):
                                label_str += '###' + tag_dict['href']
                    if label_str not in labels:
                        labels.append(label_str)
        elif tag_dict['type'] == 'Label':
            label_str = remove_html(tag_dict['name'])
            if label_str:
                if 'href' in tag_dict:
                    if isinstance(tag_dict['href'], str):
                        if resembles_url(tag_dict['href']):
                            label_str += '###' + tag_dict['href']
                if label_str not in labels:
                    labels.append(label_str)
    if not labels:
        return

    # get the id of the post
    post_id: str = remove_id_ending(post_json_object['object']['id'])
    for label in labels:
        # find the index file for this label
        labels_map_filename: str = \
            base_dir + '/labelsmaps/' + label + '.txt'
        if is_a_file(labels_map_filename):
            _remove_post_id_from_label_index(labels_map_filename, post_id)
        # find the index file for this tag
        labels_index_filename: str = \
            base_dir + '/labels/' + label + '.txt'
        if is_a_file(labels_index_filename):
            _remove_post_id_from_label_index(labels_index_filename, post_id)


def _delete_conversation_post(base_dir: str, nickname: str, domain: str,
                              post_json_object: {}) -> None:
    """Deletes a post from a conversation
    """
    if not has_object_dict(post_json_object):
        return False
    # Due to lack of AP specification maintenance, a conversation can also be
    # referred to as a thread or (confusingly) "context"
    if not post_json_object['object'].get('conversation') and \
       not post_json_object['object'].get('thread') and \
       not post_json_object['object'].get('context'):
        return False
    if not post_json_object['object'].get('id'):
        return False
    conversation_dir: str = \
        acct_dir(base_dir, nickname, domain) + '/conversation'
    if post_json_object['object'].get('conversation'):
        conversation_id: str = post_json_object['object']['conversation']
    elif post_json_object['object'].get('context'):
        conversation_id: str = post_json_object['object']['context']
    else:
        conversation_id: str = post_json_object['object']['thread']
    if not isinstance(conversation_id, str):
        return False
    conversation_id = conversation_id.replace('/', '#')
    post_id: str = post_json_object['object']['id']
    conversation_filename: str = conversation_dir + '/' + conversation_id
    if not is_a_file(conversation_filename):
        return False
    conversation_str: str = \
        load_string(conversation_filename,
                    'EX: _delete_conversation_post unable to read ' +
                    conversation_filename)
    if conversation_str is None:
        conversation_str: str = ''
    if post_id + '\n' not in conversation_str:
        return False
    conversation_str = conversation_str.replace(post_id + '\n', '')
    if conversation_str:
        save_string(conversation_str, conversation_filename,
                    'EX: _delete_conversation_post unable to write ' +
                    conversation_filename)
    else:
        if is_a_file(conversation_filename + '.muted'):
            ex_text = 'EX: _delete_conversation_post ' + \
                'unable to remove conversation ' + \
                str(conversation_filename) + '.muted'
            erase_file(conversation_filename + '.muted', ex_text)
        ex_text = 'EX: _delete_conversation_post ' + \
            'unable to remove conversation ' + \
            str(conversation_filename)
        erase_file(conversation_filename, ex_text)


def is_dm(post_json_object: {}) -> bool:
    """Returns true if the given post is a DM
    """
    dm_types: list[str] = (
        'Note', 'Event', 'Page', 'Patch', 'EncryptedMessage', 'Article'
    )
    if post_json_object['type'] != 'Create':
        return False
    if not has_object_dict(post_json_object):
        return False
    if post_json_object['object']['type'] != 'ChatMessage':
        if post_json_object['object']['type'] not in dm_types:
            return False
    if post_json_object['object'].get('moderationStatus'):
        return False
    fields: list[str] = ('to', 'cc')
    for field_name in fields:
        if not post_json_object['object'].get(field_name):
            continue
        if isinstance(post_json_object['object'][field_name], list):
            for to_address in post_json_object['object'][field_name]:
                if to_address.endswith('#Public') or \
                   to_address == 'as:Public' or \
                   to_address == 'Public':
                    return False
                if to_address.endswith('followers'):
                    return False
        elif isinstance(post_json_object['object'][field_name], str):
            if post_json_object['object'][field_name].endswith('#Public') or \
               post_json_object['object'][field_name].endswith('as:Public'):
                return False
    return True


def _is_remote_dm(domain_full: str, post_json_object: {}) -> bool:
    """Is the given post a DM from a different domain?
    """
    if not is_dm(post_json_object):
        return False
    this_post_json: dict = post_json_object
    if has_object_dict(post_json_object):
        this_post_json = post_json_object['object']
    if this_post_json.get('attributedTo'):
        attrib: str = get_attributed_to(this_post_json['attributedTo'])
        if attrib:
            if '://' + domain_full not in attrib:
                return True
    return False


def get_gemini_blog_title(message_json: dict, system_language: str) -> str:
    """Returns the title for a gemini blog post
    """
    title_text: str = ''
    title_str: str = get_summary_from_post(message_json, system_language, [])
    if title_str:
        title_text = remove_html(title_str)
    return title_text


def get_gemini_blog_published(message_json: dict, debug: bool) -> str:
    """Returns the published date for a gemini blog post
    """
    # get the publication date
    obj: dict = message_json
    if has_object_dict(message_json):
        obj = message_json['object']
    if not obj.get('published'):
        if debug:
            print('WARN: blog_to_gemini Blog post has no publication date ' +
                  str(message_json))
        return ''
    if not isinstance(obj['published'], str):
        if debug:
            print('WARN: blog_to_gemini publication date is not a string ' +
                  str(message_json))
        return ''
    if 'T' not in obj['published']:
        if debug:
            print('WARN: blog_to_gemini ' +
                  'publication date not in expected format ' +
                  obj['published'])
        return ''
    return obj['published'].split('T')[0]


def get_gemini_blog_filename(base_dir: str, nickname: str, domain: str,
                             message_json: dict, system_language: str,
                             debug: bool, testing: bool) -> str:
    """Returns the filename for a gemini blog post
    """
    title_text: str = get_gemini_blog_title(message_json, system_language)
    published: str = get_gemini_blog_published(message_json, debug)
    if not published:
        return ''
    title_text2: str = title_text.replace('.', ' ')
    title_text2 = title_text2.replace(' ', '_')
    title_text2 = title_text2.replace('"', '')

    if not testing:
        account_dir: str = acct_dir(base_dir, nickname, domain)
        gemini_blog_dir: str = account_dir + '/gemini'
    else:
        account_dir: str = base_dir
        gemini_blog_dir: str = account_dir + '/geminitest'

    gemini_blog_filename: str = \
        gemini_blog_dir + '/' + published + '_' + title_text2.lower() + '.gmi'
    return gemini_blog_filename


def get_markdown_blog_filename(base_dir: str, nickname: str, domain: str,
                               message_json: dict, system_language: str,
                               debug: bool, testing: bool) -> str:
    """Returns the filename for a markdown blog post
    """
    title_text: str = get_gemini_blog_title(message_json, system_language)
    published: str = get_gemini_blog_published(message_json, debug)
    if not published:
        return ''
    title_text2: str = title_text.replace('.', ' ')
    title_text2 = title_text2.replace(' ', '_')
    title_text2 = title_text2.replace('"', '')

    if not testing:
        account_dir: str = acct_dir(base_dir, nickname, domain)
        markdown_blog_dir: str = account_dir + '/markdown'
    else:
        account_dir: str = base_dir
        markdown_blog_dir: str = account_dir + '/markdowntest'

    markdown_blog_filename: str = \
        markdown_blog_dir + '/' + published + '_' + title_text2.lower() + '.md'
    return markdown_blog_filename


def get_micron_blog_filename(base_dir: str, nickname: str, domain: str,
                             message_json: dict, system_language: str,
                             debug: bool, testing: bool) -> str:
    """Returns the filename for a micron blog post
    """
    title_text: str = get_gemini_blog_title(message_json, system_language)
    published: str = get_gemini_blog_published(message_json, debug)
    if not published:
        return ''
    title_text2: str = title_text.replace('.', ' ')
    title_text2 = title_text2.replace(' ', '_')
    title_text2 = title_text2.replace('"', '')

    if not testing:
        account_dir: str = acct_dir(base_dir, nickname, domain)
        micron_blog_dir: str = account_dir + '/micron'
    else:
        account_dir: str = base_dir
        micron_blog_dir: str = account_dir + '/microntest'

    micron_blog_filename: str = \
        micron_blog_dir + '/' + published + '_' + title_text2.lower() + '.mu'
    return micron_blog_filename


def delete_post(base_dir: str, http_prefix: str,
                nickname: str, domain: str, post_filename: str,
                debug: bool, recent_posts_cache: {},
                manual: bool) -> bool:
    """Recursively deletes a post and its replies and attachments
    Returns True if deleted
    """
    post_json_object: dict = load_json(post_filename)
    if not post_json_object:
        # remove any replies
        _delete_post_remove_replies(base_dir, nickname, domain,
                                    http_prefix, post_filename,
                                    recent_posts_cache, debug, manual)
        # finally, remove the post itself
        ex_text = 'EX: delete_post unable to delete post ' + \
            str(post_filename)
        if erase_file(post_filename, ex_text):
            return True
        return False

    # don't allow DMs to be deleted if they came from a different instance
    # otherwise this breaks expectations about how DMs should operate
    # i.e. DMs should only be removed if they are manually deleted
    if not manual:
        if _is_remote_dm(domain, post_json_object):
            if debug:
                print('DEBUG: remote DM not deleted ' + post_filename)
            return False

    # don't allow deletion of bookmarked posts
    if _is_bookmarked(base_dir, nickname, domain, post_filename):
        if debug:
            print('DEBUG: bookmarked post not deleted ' + post_filename)
        return False

    # don't remove replies to blog posts
    if _is_reply_to_blog_post(base_dir, nickname, domain,
                              post_json_object):
        if debug:
            print('DEBUG: reply to blog post not deleted ' + post_filename)
        return False

    # delete gemini blog post
    gemini_blog_filename: str = \
        get_gemini_blog_filename(base_dir, nickname, domain,
                                 post_json_object, '',
                                 debug, False)
    if gemini_blog_filename:
        if is_a_file(gemini_blog_filename):
            ex_text = 'EX: delete_post unable to delete gemini post ' + \
                str(gemini_blog_filename)
            if erase_file(gemini_blog_filename, ex_text):
                return True

    # delete markdown blog post
    markdown_blog_filename: str = \
        get_markdown_blog_filename(base_dir, nickname, domain,
                                   post_json_object, '',
                                   debug, False)
    if markdown_blog_filename:
        if is_a_file(markdown_blog_filename):
            ex_text = 'EX: delete_post unable to delete markdown post ' + \
                str(markdown_blog_filename)
            if erase_file(markdown_blog_filename, ex_text):
                return True

    # delete micron blog post
    micron_blog_filename: str = \
        get_micron_blog_filename(base_dir, nickname, domain,
                                 post_json_object, '',
                                 debug, False)
    if micron_blog_filename:
        if is_a_file(micron_blog_filename):
            ex_text = 'EX: delete_post unable to delete micron post ' + \
                str(micron_blog_filename)
            if erase_file(micron_blog_filename, ex_text):
                return True

    # remove from recent posts cache in memory
    remove_post_from_cache(post_json_object, recent_posts_cache)

    # remove from src.conversation index
    _delete_conversation_post(base_dir, nickname, domain, post_json_object)

    # remove any attachment
    _remove_attachment(base_dir, http_prefix, nickname, domain,
                       post_json_object)

    extensions: list[str] = (
        'votes', 'arrived', 'muted', 'tts', 'reject', 'mitm', 'edits', 'seen'
    )
    for ext in extensions:
        ext_filename: str = post_filename + '.' + ext
        if is_a_file(ext_filename):
            ex_text = 'EX: delete_post unable to remove ext ' + \
                str(ext_filename)
            erase_file(ext_filename, ex_text)
        elif post_filename.endswith('.json'):
            ext_filename = post_filename.replace('.json', '') + '.' + ext
            if is_a_file(ext_filename):
                ex_text = 'EX: delete_post unable to remove ext ' + \
                    str(ext_filename)
                erase_file(ext_filename, ex_text)

    # remove cached html version of the post
    delete_cached_html(base_dir, nickname, domain, post_json_object)

    has_object: bool = False
    if post_json_object.get('object'):
        has_object = True

    # remove from moderation index file
    if has_object:
        if has_object_dict(post_json_object):
            if post_json_object['object'].get('moderationStatus'):
                if post_json_object.get('id'):
                    post_id: str = remove_id_ending(post_json_object['id'])
                    remove_moderation_post_from_index(base_dir, post_id, debug)

    # remove any hashtags and labels index entries
    if has_object:
        _delete_hashtags_on_post(base_dir, post_json_object)
        _delete_labels_on_post(base_dir, post_json_object)

    # remove any replies
    _delete_post_remove_replies(base_dir, nickname, domain,
                                http_prefix, post_filename,
                                recent_posts_cache, debug, manual)
    # finally, remove the post itself
    ex_text = 'EX: delete_post unable to delete post ' + \
        str(post_filename)
    if erase_file(post_filename, ex_text):
        return True
    return False


def _is_valid_language(text: str) -> bool:
    """Returns true if the given text contains a valid
    natural language string
    """
    natural_languages: dict = {
        "Latin": [65, 866],
        "Greek": [880, 1280],
        "isArmenian": [1328, 1424],
        "isHebrew": [1424, 1536],
        "Arabic": [1536, 1792],
        "Syriac": [1792, 1872],
        "Thaan": [1920, 1984],
        "Devanagari": [2304, 2432],
        "Bengali": [2432, 2560],
        "Gurmukhi": [2560, 2688],
        "Gujarati": [2688, 2816],
        "Oriya": [2816, 2944],
        "Tamil": [2944, 3072],
        "Japanese_hiragana1": [12353, 12436],
        "Japanese_hiragana2": [12441, 12446],
        "Japanese_hiragana3": [12437, 12438],
        "Japanese_hiragana4": [12447, 12447],
        "Japanese_KanaA1": [110848, 110878],
        "Japanese_KanaA2": [110879, 110882],
        "Japanese_KanaB1": [110576, 110579],
        "Japanese_KanaB2": [110581, 110587],
        "Japanese_KanaB3": [110589, 110590],
        "Japanese_KanaSup1": [110592, 110593],
        "Japanese_KanaSup2": [110594, 110847],
        "Japanese_SmallKana1": [110928, 110930],
        "Japanese_SmallKana2": [110948, 110951],
        "Japanese_SmallKana3": [110898, 110933],
        "Japanese_Katakana1": [12449, 12534],
        "Japanese_Katakana2": [12539, 12542],
        "Japanese_Katakana3": [12535, 12538],
        "Japanese_Katakana4": [12448, 12543],
        "Japanese_KatakanaPhon": [12784, 12799],
        "CJK1": [19968, 25343],
        "CJK2": [25344, 30719],
        "CJK3": [30720, 36095],
        "CJK4": [36096, 40959],
        "CJKExtA": [13312, 19903],
        "CJKExtB1": [131072, 136703],
        "CJKExtB2": [136704, 143615],
        "CJKExtB3": [143616, 148991],
        "CJKExtB4": [148992, 155903],
        "CJKExtB5": [155904, 161279],
        "CJKExtB6": [161280, 168191],
        "CJKExtB7": [168192, 173791],
        "CJKExtC": [173824, 177983],
        "CJKExtD": [177984, 178207],
        "CJKExtE": [178208, 183983],
        "CJKExtF": [183984, 191471],
        "CJKExtG": [196608, 201551],
        "CJKExtH": [201552, 205743],
        "CJKExtI": [191472, 192095],
        "CJKExtJ": [205744, 210047],
        "CJKcompat": [63744, 64255],
        "CJKcompatLegacy": [13056, 13311],
        "CJKcompatLegacyForms": [65072, 65103],
        "CJKcompatLegacyIdeo": [63744, 64255],
        "CJKcompatLegacyIdeoSupp": [194560, 195103],
        "Telugu": [3072, 3200],
        "Kannada": [3200, 3328],
        "Malayalam": [3328, 3456],
        "Sinhala": [3456, 3584],
        "Thai": [3584, 3712],
        "Lao": [3712, 3840],
        "Tibetan": [3840, 4096],
        "Myanmar": [4096, 4256],
        "Georgian": [4256, 4352],
        "HangulJamo": [4352, 4608],
        "Cherokee": [5024, 5120],
        "UCAS": [5120, 5760],
        "Ogham": [5760, 5792],
        "Runic": [5792, 5888],
        "Khmer": [6016, 6144],
        "Hangul Syllables": [44032, 55203],
        "Hangul Jamo": [4352, 4607],
        "Hangul Compatibility Jamo": [12592, 12687],
        "Hangul Jamo Extended-A": [43360, 43391],
        "Hangul Jamo Extended-B": [55216, 55295],
        "Mongolian": [6144, 6320],
        "Cyrillic": [1024, 1279],
        "Cyrillic Supplement": [1280, 1327],
        "Cyrillic Extended A": [11744, 11775],
        "Cyrillic Extended B": [42560, 42655],
        "Cyrillic Extended C": [7296, 7311],
        "Phonetic Extensions": [7467, 7544],
        "Combining Half Marks": [65070, 65071]
    }
    for char in text:
        # allowed characters
        if char.isdigit() or char == '_':
            if '__' not in text:
                continue
        char_allowed = False
        for check_char in ('.', '-'):
            if char == check_char and \
               not text.startswith(check_char) and \
               not text.endswith(check_char):
                if check_char + check_char not in text:
                    char_allowed = True
                    break
        if char_allowed:
            continue
        # character should exist in at least one language
        char_found = False
        for _, lang_range in natural_languages.items():
            if ord(char) in range(lang_range[0], lang_range[1]):
                char_found = True
                break
        if not char_found:
            return False
    return True


def _get_reserved_words() -> str:
    """Returns a list of reserved words which should not be
    used for nicknames in order to avoid confusion
    """
    return ('inbox', 'dm', 'outbox', 'following',
            'public', 'followers', 'category',
            'channel', 'calendar', 'video-channels',
            'videos', 'tlreplies', 'tlmedia', 'tlblogs',
            'tlblogs', 'tlfeatures',
            'moderation', 'moderationaction',
            'activity', 'undo', 'pinned',
            'actor', 'Actor', 'instance.actor',
            'reply', 'replies', 'question', 'like',
            'likes', 'user', 'users', 'statuses',
            'tags', 'author', 'accounts', 'headers', 'snac',
            'channels', 'profile', 'u', 'c',
            'updates', 'repeat', 'announce',
            'shares', 'fonts', 'icons', 'avatars',
            'welcome', 'helpimages',
            'bookmark', 'bookmarks', 'tlbookmarks',
            'ignores', 'linksmobile', 'newswiremobile',
            'minimal', 'search', 'eventdelete',
            'searchemoji', 'catalog', 'conversationId', 'thread',
            'mention', 'http', 'https', 'ipfs', 'ipns',
            'ontologies', 'data', 'postedit', 'moved',
            'inactive', 'activitypub', 'actors',
            'note', 'notes', 'offers', 'wanted', 'honk',
            'button', 'post', 'item', 'comment',
            'content', 'federation', 'elsewhere',
            'article', 'activity', 'featured', 'collections')


def get_nickname_validation_pattern() -> str:
    """Returns a html text input validation pattern for nickname
    """
    reserved_names: list[str] = _get_reserved_words()
    pattern: str = ''
    for word in reserved_names:
        if pattern:
            pattern += '(?!.*\\b' + word + '\\b)'
        else:
            pattern = '^(?!.*\\b' + word + '\\b)'
    return pattern + '.*${1,30}'


def _is_reserved_name(nickname: str) -> bool:
    """Is the given nickname reserved for some special function?
    """
    reserved_names: list[str] = (
        'users', 'accounts', 'profile', 'statuses', 'packs', 'backend',
        'search', 'channel', 'config', 'settings', 'credentials', 'apis',
        'http', 'https', 'ipfs', 'ipns', 'laravel', 'root', 'webmail',
        'mail', 'statistics', 'featured', 'collections'
    )
    if nickname in reserved_names:
        return True
    return False


def valid_nickname(domain: str, nickname: str) -> bool:
    """Is the given nickname valid?
    """
    if not nickname or not domain:
        return False
    if len(nickname) == 0:
        return False
    if len(nickname) > 64:
        return False
    if not _is_valid_language(nickname):
        return False
    forbidden_chars: list[str] = (' ', '/', ':', '@')
    for char in forbidden_chars:
        if char in nickname:
            return False
    if contains_invalid_actor_url_chars(nickname):
        return False
    # this should only apply for the shared inbox
    if nickname == domain:
        return False
    if _is_reserved_name(nickname):
        return False
    if evil_nickname(nickname):
        return False
    return True


def no_of_accounts(base_dir: str) -> bool:
    """Returns the number of accounts on the system
    """
    account_ctr: int = 0
    dir_str: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for account in dirs:
            if is_account_dir(account):
                account_ctr += 1
        break
    return account_ctr


def no_of_active_accounts_monthly(base_dir: str, months: int) -> bool:
    """Returns the number of accounts on the system this month
    """
    account_ctr: int = 0
    curr_time = int(time.time())
    month_seconds: int = int(60*60*24*30*months)
    dir_str: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for account in dirs:
            if not is_account_dir(account):
                continue
            last_used_filename: str = \
                dir_str + '/' + account + '/.lastUsed'
            if not is_a_file(last_used_filename):
                continue
            last_used: str = \
                load_string(last_used_filename,
                            'EX: no_of_active_accounts_monthly ' +
                            'unable to read ' + last_used_filename)
            if last_used:
                if last_used.isdigit():
                    time_diff = curr_time - int(last_used)
                    if time_diff < month_seconds:
                        account_ctr += 1
        break
    return account_ctr


def copytree(src: str, dst: str, symlinks: str, ignore: bool) -> None:
    """Copy a directory
    """
    for item in os.listdir(src):
        s_dir = os.path.join(src, item)
        d_dir = os.path.join(dst, item)
        if is_a_dir(s_dir):
            shutil.copytree(s_dir, d_dir, symlinks, ignore)
        else:
            shutil.copy2(s_dir, d_dir)


def get_cached_post_directory(base_dir: str,
                              nickname: str, domain: str) -> str:
    """Returns the directory where the html post cache exists
    """
    html_post_cache_dir: str = \
        acct_dir(base_dir, nickname, domain) + '/postcache'
    return html_post_cache_dir


def get_cached_post_filename(base_dir: str, nickname: str, domain: str,
                             post_json_object: {}) -> str:
    """Returns the html cache filename for the given post
    """
    cached_post_dir: str = \
        get_cached_post_directory(base_dir, nickname, domain)
    if not is_a_dir(cached_post_dir):
        # print('ERROR: invalid html cache directory ' + cached_post_dir)
        return None
    if '@' not in cached_post_dir:
        # print('ERROR: invalid html cache directory ' + cached_post_dir)
        return None
    cached_post_id: str = remove_id_ending(post_json_object['id'])
    cached_post_filename: str = \
        cached_post_dir + '/' + cached_post_id.replace('/', '#')
    return cached_post_filename + '.html'


def file_last_modified(filename: str) -> str:
    """Returns the date when a file was last modified
    """
    time_val = os.path.getmtime(filename)
    modified_time = \
        datetime.datetime.fromtimestamp(time_val, datetime.timezone.utc)
    return modified_time.strftime("%Y-%m-%dT%H:%M:%SZ")


def file_created_date(filename: str) -> str:
    """Returns the date when a file was created
    """
    time_val = os.path.getctime(filename)
    created_time = \
        datetime.datetime.strptime(time_val, "%a %b %d %H:%M:%S %Y")
    return created_time.strftime("%Y-%m-%dT%H:%M:%SZ")


def get_css(css_filename: str) -> str:
    """Retrieves the css for a given file, or from a cache
    """
    # does the css file exist?
    if not is_a_file(css_filename):
        return None

    css: str = load_string(css_filename,
                           'EX: get_css unable to read ' + css_filename)
    if css:
        return css
    return None


def get_file_case_insensitive(path: str) -> str:
    """Returns a case specific filename given a case insensitive version of it
    """
    if is_a_file(path):
        return path
    if path != path.lower():
        if is_a_file(path.lower()):
            return path.lower()
    return None


def camel_case_split(text: str) -> str:
    """ Splits CamelCase into "Camel Case"
    """
    matches = re.finditer('.+?(?:(?<=[a-z])(?=[A-Z])|' +
                          '(?<=[A-Z])(?=[A-Z][a-z])|$)', text)
    if not matches:
        return text
    result_str: str = ''
    for word in matches:
        result_str += word.group(0) + ' '
    return result_str.strip()


def convert_to_snake_case(text: str) -> str:
    """Convert camel case to snake case
    """
    return camel_case_split(text).lower().replace(' ', '_')


def _convert_to_camel_case(text: str) -> str:
    """Convers a snake case string to camel case
    """
    if '_' not in text:
        return text
    words: list = text.split('_')
    result: str = ''
    ctr: int = 0
    for wrd in words:
        if ctr > 0:
            result += wrd.title()
        else:
            result = wrd.lower()
        ctr += 1
    return result


def reject_post_id(base_dir: str, nickname: str, domain: str,
                   post_id: str, recent_posts_cache: {},
                   debug: bool) -> None:
    """ Marks the given post as rejected,
    for example an announce which is too old
    """
    post_filename: str = locate_post(base_dir, nickname, domain, post_id)
    if not post_filename:
        return

    post_url = None
    if recent_posts_cache.get('index'):
        # if this is a full path then remove the directories
        index_filename: str = post_filename
        if '/' in post_filename:
            index_filename = post_filename.split('/')[-1]

        # filename of the post without any extension or path
        # This should also correspond to any index entry in
        # the posts cache
        post_url: str = remove_eol(index_filename)
        post_url = post_url.replace('.json', '').strip()

        if post_url in recent_posts_cache['index']:
            if recent_posts_cache['json'].get(post_url):
                del recent_posts_cache['json'][post_url]
            if recent_posts_cache['html'].get(post_url):
                del recent_posts_cache['html'][post_url]

    save_flag_file(post_filename + '.reject',
                   'EX: reject_post_id unable to write ' +
                   post_filename + '.reject')

    # if the post is in the inbox index then remove it
    index_file: str = \
        acct_dir(base_dir, nickname, domain) + '/inbox.index'
    if not post_url:
        index_filename: str = post_filename
        if '/' in post_filename:
            index_filename = post_filename.split('/')[-1]
        post_url: str = remove_eol(index_filename)
        post_url = post_url.replace('.json', '').strip()
    post_url2: str = post_url.replace('/', '#') + '.json'
    remove_post_from_index(post_url2, debug, index_file)


def load_translations_from_file(base_dir: str, language: str) -> ({}, str):
    """Returns the translations dictionary
    """
    if not is_a_dir(base_dir + '/translations'):
        print('ERROR: translations directory not found')
        return None, None
    if not language:
        system_language: str = locale.getlocale()[0]
    else:
        system_language: str = language
    if not system_language:
        system_language: str = 'en'
    if '_' in system_language:
        system_language: str = system_language.split('_')[0]
    while '/' in system_language:
        system_language: str = system_language.split('/')[1]
    if '.' in system_language:
        system_language: str = system_language.split('.')[0]
    translations_file: str = base_dir + '/translations/' + \
        system_language + '.json'
    if not is_a_file(translations_file):
        system_language: str = 'en'
        translations_file: str = base_dir + '/translations/' + \
            system_language + '.json'
    return load_json(translations_file), system_language


def dm_allowed_from_domain(base_dir: str,
                           nickname: str, domain: str,
                           sending_actor_domain: str) -> bool:
    """When a DM is received and the .followDMs flag file exists
    Then optionally some domains can be specified as allowed,
    regardless of individual follows.
    i.e. Mostly you only want DMs from followers, but there are
    a few particular instances that you trust
    """
    dm_allowed_instances_file: str = \
        acct_dir(base_dir, nickname, domain) + '/dmAllowedInstances.txt'
    if not is_a_file(dm_allowed_instances_file):
        return False
    if text_in_file(sending_actor_domain + '\n', dm_allowed_instances_file):
        return True
    return False


def permitted_dir(path: str) -> bool:
    """These are special paths which should not be accessible
       directly via GET or POST
    """
    if string_starts_with(path,
                          ('/wfendpoints', '/keys', '/accounts')):
        return False
    return True


def user_agent_domain(user_agent: str, debug: bool) -> str:
    """If the User-Agent string contains a domain
    then return it
    """
    if 'https://' not in user_agent and 'http://' not in user_agent:
        return None
    agent_domain: str = ''
    if 'https://' in user_agent:
        agent_domain = user_agent.split('https://')[1].strip()
    else:
        agent_domain = user_agent.split('http://')[1].strip()
    if '/' in agent_domain:
        agent_domain = agent_domain.split('/')[0]
    if ')' in agent_domain:
        agent_domain = agent_domain.split(')')[0].strip()
    if ' ' in agent_domain:
        agent_domain = agent_domain.replace(' ', '')
    if ';' in agent_domain:
        agent_domain = agent_domain.replace(';', '')
    if '.' not in agent_domain:
        return None
    if debug:
        print('User-Agent Domain: ' + agent_domain)
    return agent_domain


def get_alt_path(actor: str, domain_full: str, calling_domain: str) -> str:
    """Returns alternate path from the actor
    eg. https://clearnetdomain/path becomes http://oniondomain/path
    """
    post_actor: str = actor
    if calling_domain not in actor and domain_full in actor:
        if calling_domain.endswith('.onion') or \
           calling_domain.endswith('.i2p') or \
           is_yggdrasil_address(calling_domain) or \
           local_network_host(calling_domain):
            post_actor = \
                'http://' + calling_domain + actor.split(domain_full)[1]
            print('Changed POST domain from ' + actor + ' to ' + post_actor)
    return post_actor


def get_actor_property_url(actor_json: {}, property_name: str) -> str:
    """Returns a url property from an actor
    """
    if not actor_json.get('attachment'):
        return ''
    property_name: str = property_name.lower()
    for property_value in actor_json['attachment']:
        if not isinstance(property_value, dict):
            print("WARN: actor attachment is not dict: " + str(property_value))
            continue
        name_value: str = None
        if not isinstance(property_value, dict):
            print("WARN: Actor attachment is not dict: " + str(property_value))
            continue
        if property_value.get('name'):
            if isinstance(property_value['name'], str):
                name_value = property_value['name']
        elif property_value.get('schema:name'):
            if isinstance(property_value['schema:name'], str):
                name_value = property_value['schema:name']
        if not name_value:
            continue
        name_value_lower = name_value.lower()
        if not name_value_lower.startswith(property_name) and \
           not name_value_lower.endswith(property_name):
            continue
        if not property_value.get('type'):
            continue
        if not isinstance(property_value['type'], str):
            continue
        prop_value_name, _ = \
            get_attachment_property_value(property_value)
        if not prop_value_name:
            continue
        if not property_value['type'].endswith('PropertyValue'):
            continue
        property_value['value'] = property_value[prop_value_name].strip()
        prefixes = get_protocol_prefixes()
        prefix_found: bool = False
        prop_value = remove_html(property_value[prop_value_name])
        for prefix in prefixes:
            if prop_value.startswith(prefix):
                prefix_found = True
                break
        if not prefix_found:
            continue
        if '.' not in prop_value:
            continue
        if ' ' in prop_value:
            continue
        if ',' in prop_value:
            continue
        return prop_value
    return ''


def remove_domain_port(domain: str) -> str:
    """If the domain has a port appended then remove it
    eg. mydomain.com:80 becomes mydomain.com
    """
    if ':' in domain:
        if domain.startswith('did:'):
            return domain
        if ']:' not in domain:
            if '[' not in domain:
                domain = domain.split(':')[0]
        else:
            domain = domain.split(']:')[0] + ']'
    return domain


def get_port_from_domain(domain: str) -> int:
    """If the domain has a port number appended then return it
    eg. mydomain.com:80 returns 80
    """
    if ':' in domain:
        if domain.startswith('did:'):
            return None
        port_str: str = ''
        if ']:' not in domain:
            if '[' not in domain:
                port_str = domain.split(':')[1]
        else:
            port_str = domain.split(']:')[1]
        if port_str:
            if '/' in port_str:
                port_str = port_str.split('/')[0]
            if port_str.isdigit():
                return int(port_str)
    return None


def valid_url_prefix(url: str) -> bool:
    """Does the given url have a valid prefix?
    """
    if '/' not in url:
        return False
    prefixes: list[str] = ('https:', 'http:', 'hyper:', 'i2p:', 'gnunet:')
    for pre in prefixes:
        if url.startswith(pre):
            return True
    return False


def valid_password(password: str, debug: bool) -> bool:
    """Returns true if the given password contains valid characters and
    is within a range of lengths
    """
    if len(password) < 8 or len(password) > 1024:
        if debug:
            print('WARN: password length out of range (8-255): ' +
                  str(len(password)))
        return False
    # check for trailing end of line or carriage returns
    if remove_eol(password) != password:
        return False
    return True


def get_currencies() -> {}:
    """Returns a dictionary of currencies
    """
    return {
        "CA$": "CAD",
        "J$": "JMD",
        "£": "GBP",
        "€": "EUR",
        "؋": "AFN",
        "ƒ": "AWG",
        "₼": "AZN",
        "Br": "BYN",
        "BZ$": "BZD",
        "$b": "BOB",
        "KM": "BAM",
        "P": "BWP",
        "лв": "BGN",
        "R$": "BRL",
        "៛": "KHR",
        "$U": "UYU",
        "RD$": "DOP",
        "$": "USD",
        "₡": "CRC",
        "kn": "HRK",
        "₱": "CUP",
        "Kč": "CZK",
        "kr": "NOK",
        "¢": "GHS",
        "Q": "GTQ",
        "L": "HNL",
        "Ft": "HUF",
        "Rp": "IDR",
        "₹": "INR",
        "﷼": "IRR",
        "₪": "ILS",
        "¥": "JPY",
        "₩": "KRW",
        "₭": "LAK",
        "ден": "MKD",
        "RM": "MYR",
        "₨": "MUR",
        "₮": "MNT",
        "MT": "MZN",
        "C$": "NIO",
        "₦": "NGN",
        "Gs": "PYG",
        "zł": "PLN",
        "lei": "RON",
        "₽": "RUB",
        "Дин": "RSD",
        "S": "SOS",
        "R": "ZAR",
        "CHF": "CHF",
        "NT$": "TWD",
        "฿": "THB",
        "TT$": "TTD",
        "₴": "UAH",
        "Bs": "VEB",
        "₫": "VND",
        "Z$": "ZQD"
    }


def get_supported_languages(base_dir: str) -> []:
    """Returns a list of supported languages
    """
    translations_dir: str = base_dir + '/translations'
    languages_str: list[str] = []
    for _, _, files in os.walk(translations_dir):
        for fname in files:
            if not fname.endswith('.json'):
                continue
            lang: str = fname.split('.')[0]
            if len(lang) == 2:
                languages_str.append(lang)
        break
    return languages_str


def get_category_types(base_dir: str) -> []:
    """Returns the list of ontologies
    """
    ontology_dir: str = base_dir + '/ontology'
    categories: list[str] = []
    for _, _, files in os.walk(ontology_dir):
        for fname in files:
            if not fname.endswith('.json'):
                continue
            if '#' in fname or '~' in fname:
                continue
            if fname.startswith('custom'):
                continue
            ontology_filename: str = fname.split('.')[0]
            if 'Types' in ontology_filename:
                categories.append(ontology_filename.replace('Types', ''))
        break
    return categories


def get_shares_files_list() -> []:
    """Returns the possible shares files
    """
    return ('shares', 'wanted')


def replace_users_with_at(actor: str) -> str:
    """ https://domain/users/nick becomes https://domain/@nick
    """
    u_paths = get_user_paths()
    for path in u_paths:
        if path in actor:
            if '/@/' not in actor:
                actor = actor.replace(path, '/@')
            break
    return actor


def get_actor_from_post(post_json_object: {}) -> str:
    """Gets the actor url from the given post
    """
    if not post_json_object.get('actor'):
        return ''

    actor_id = None
    if isinstance(post_json_object['actor'], str):
        # conventionally the actor is just a string url
        actor_id = post_json_object['actor']
    elif isinstance(post_json_object['actor'], dict):
        # in pixelfed/friendica the actor is sometimes a dict
        # with a lot of properties
        if post_json_object['actor'].get('id'):
            if isinstance(post_json_object['actor']['id'], str):
                actor_id = post_json_object['actor']['id']

    if actor_id:
        # looks vaguely like a url
        if resembles_url(actor_id):
            return actor_id
    return ''


def has_actor(post_json_object: {}, debug: bool) -> bool:
    """Does the given post have an actor?
    """
    if post_json_object.get('actor'):
        actor_url: str = get_actor_from_post(post_json_object)
        if '#' in actor_url or not actor_url:
            return False
        return True
    if debug:
        if post_json_object.get('type'):
            msg: str = post_json_object['type'] + ' has missing actor'
            if post_json_object.get('id'):
                msg += ' ' + post_json_object['id']
            print(msg)
    return False


def has_object_string_type(post_json_object: {}, debug: bool) -> bool:
    """Does the given post have a type field within an object dict?
    """
    if not has_object_dict(post_json_object):
        if debug:
            print('has_object_string_type no object found')
        return False
    if post_json_object['object'].get('type'):
        if isinstance(post_json_object['object']['type'], str):
            return True
        if post_json_object.get('type'):
            print('DEBUG: ' + post_json_object['type'] +
                  ' type within object is not a string ' +
                  str(post_json_object))
    if debug:
        print('No type field within object ' + post_json_object['id'])
    return False


def has_object_string_object(post_json_object: {}, debug: bool) -> bool:
    """Does the given post have an object string field within an object dict?
    """
    if not has_object_dict(post_json_object):
        if debug:
            print('has_object_string_type no object found')
        return False
    if post_json_object['object'].get('object'):
        if isinstance(post_json_object['object']['object'], str):
            return True
        if debug:
            if post_json_object.get('type'):
                print('DEBUG: ' + post_json_object['type'] +
                      ' object within dict is not a string')
    if debug:
        print('No object field within dict ' + post_json_object['id'])
    return False


def has_object_string(post_json_object: {}, debug: bool) -> bool:
    """Does the given post have an object string field?
    """
    if post_json_object.get('object'):
        if isinstance(post_json_object['object'], str):
            return True
        if debug:
            if post_json_object.get('type'):
                print('DEBUG: ' + post_json_object['type'] +
                      ' object is not a string')
    if debug:
        print('No object field within post ' + post_json_object['id'])
    return False


def get_new_post_endpoints() -> []:
    """Returns a list of endpoints for new posts
    """
    return (
        'newpost', 'newblog', 'newunlisted', 'newfollowers', 'newdm',
        'newreminder', 'newreport', 'newquestion', 'newshare', 'newwanted',
        'editblogpost', 'newreadingstatus'
    )


def get_fav_filename_from_url(base_dir: str, favicon_url: str) -> str:
    """Returns the cached filename for a favicon based upon its url
    """
    if '://' in favicon_url:
        favicon_url = favicon_url.split('://')[1]
    if '/favicon.' in favicon_url:
        favicon_url = favicon_url.replace('/favicon.', '.')
    return base_dir + '/favicons/' + favicon_url.replace('/', '-')


def valid_hash_tag(hashtag: str) -> bool:
    """Returns true if the give hashtag contains valid characters
    """
    # long hashtags are not valid
    if len(hashtag) >= 32:
        return False
    # numbers are not permitted to be hashtags
    if hashtag.isdigit() or '.' in hashtag or '-' in hashtag:
        return False
    if set(hashtag).issubset(VALID_HASHTAG_CHARS):
        return True
    if _is_valid_language(hashtag):
        return True
    return False


def valid_content_label(label: str) -> bool:
    """Returns true if the give content label contains valid characters
    """
    # long labels are not valid
    if len(label) >= 32:
        return False
    if set(label).issubset(VALID_LABEL_CHARS):
        return True
    if _is_valid_language(label):
        return True
    return False


def load_bold_reading(base_dir: str) -> {}:
    """Returns a dictionary containing the bold reading status for each account
    """
    bold_reading: dict = {}
    dir_str: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for acct in dirs:
            if '@' not in acct:
                continue
            if acct.startswith('inbox@') or acct.startswith('Actor@'):
                continue
            bold_reading_filename = dir_str + '/' + acct + '/.boldReading'
            if is_a_file(bold_reading_filename):
                nickname = acct.split('@')[0]
                bold_reading[nickname] = True
        break
    return bold_reading


def load_hide_follows(base_dir: str) -> {}:
    """Returns a dictionary containing the hide follows status for each account
    """
    hide_follows: dict = {}
    dir_str: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for acct in dirs:
            if '@' not in acct:
                continue
            if acct.startswith('inbox@') or acct.startswith('Actor@'):
                continue
            hide_follows_filename = dir_str + '/' + acct + '/.hideFollows'
            if is_a_file(hide_follows_filename):
                nickname = acct.split('@')[0]
                hide_follows[nickname] = True
        break
    return hide_follows


def load_hide_recent_posts(base_dir: str) -> {}:
    """Returns a dictionary containing the hide recent posts status
    for each account
    """
    hide_recent_posts: dict = {}
    dir_str: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for acct in dirs:
            if '@' not in acct:
                continue
            if acct.startswith('inbox@') or acct.startswith('Actor@'):
                continue
            hide_recent_posts_filename: str = \
                dir_str + '/' + acct + '/.hideRecentPosts'
            if is_a_file(hide_recent_posts_filename):
                nickname: str = acct.split('@')[0]
                hide_recent_posts[nickname] = True
        break
    return hide_recent_posts


def _is_onion_request(calling_domain: str, referer_domain: str,
                      domain: str, onion_domain: str) -> bool:
    """Do the given domains indicate that this is a request
    from an onion instance
    """
    if not onion_domain:
        return False
    if domain == onion_domain:
        return True
    if calling_domain.endswith('.onion'):
        return True
    if not referer_domain:
        return False
    if referer_domain.endswith('.onion'):
        return True
    return False


def _is_i2p_request(calling_domain: str, referer_domain: str,
                    domain: str, i2p_domain: str) -> bool:
    """Do the given domains indicate that this is a request
    from an i2p instance
    """
    if not i2p_domain:
        return False
    if domain == i2p_domain:
        return True
    if calling_domain.endswith('.i2p'):
        return True
    if not referer_domain:
        return False
    if referer_domain.endswith('.i2p'):
        return True
    return False


def is_yggdrasil_address(domain: str) -> bool:
    """is the given domain a yggdrassil address?
    """
    if not domain.startswith('[2') and \
       not domain.startswith('[3'):
        return False
    if not domain.endswith(']'):
        if ']:' in domain:
            if not domain.split(']:')[1].isdigit():
                return False
            domain = domain.split(']:')[0] + ']'
        else:
            return False
    if domain.startswith('[2'):
        if domain.count(':') != 7:
            return False
    else:
        if domain.count(':') != 5:
            return False
    return True


def is_yggdrasil_url(url: str) -> bool:
    """does the given url contain a yggdrassil domain?
    """
    if '[' not in url:
        return False
    url2 = '[' + url.split('[', 1)[1]
    if ']' not in url2:
        return False
    domain = url2.split(']')[0] + ']'
    if ':' not in domain:
        return False
    return is_yggdrasil_address(domain)


def _is_yggdrasil_request(calling_domain: str, referer_domain: str,
                          domain: str, yggdrasil_domain: str) -> bool:
    """Do the given domains indicate that this is a request
    from a yggdrasil instance
    """
    if not yggdrasil_domain:
        return False
    if domain == yggdrasil_domain:
        return True
    if is_yggdrasil_address(calling_domain):
        return True
    if not referer_domain:
        return False
    if is_yggdrasil_address(referer_domain):
        return True
    return False


def disallow_reply(content: str) -> bool:
    """Are replies not allowed for the given post?
    """
    disallow_strings: list[str] = (
        ':reply_no:',
        ':noreply:',
        ':noreplies:',
        ':no_reply:',
        ':no_replies:',
        ':no_responses:',
        ':replies_no:',
        'dont_at_me',
        'do not reply',
        "don't reply",
        "don't @ me",
        'dont@me',
        'dontatme',
        'noresponses'
    )
    content_lower: str = content.lower()
    for diss in disallow_strings:
        if diss in content_lower:
            return True
    return False


def get_attachment_property_value(property_value: {}) -> (str, str):
    """Returns the fieldname and value for an attachment property
    """
    prop_value = None
    prop_value_name = None
    if property_value.get('value'):
        prop_value = property_value['value']
        prop_value_name = 'value'
    elif property_value.get('http://schema.org#value'):
        prop_value_name = 'http://schema.org#value'
        prop_value = property_value[prop_value_name]
    elif property_value.get('https://schema.org#value'):
        prop_value_name = 'https://schema.org#value'
        prop_value = property_value[prop_value_name]
    elif property_value.get('href'):
        prop_value_name = 'href'
        prop_value = property_value[prop_value_name]
    return prop_value_name, prop_value


def safe_system_string(text: str) -> str:
    """Returns a safe version of a string which can be used within a
    system command
    """
    text = text.replace('$(', '(').replace('`', '')
    return text


def get_json_content_from_accept(accept: str) -> str:
    """returns the json content type for the given accept
    """
    protocol_str: str = 'application/json'
    if accept:
        if 'application/ld+json' in accept:
            protocol_str = 'application/ld+json'
    return protocol_str


def dont_speak_hashtags(content: str) -> str:
    """Ensure that hashtags aren't announced by screen readers
    """
    if not content:
        return content
    return content.replace('>#<span',
                           '><span aria-hidden="true">#</span><span')


def load_min_images_for_accounts(base_dir: str) -> []:
    """Loads a list of nicknames for accounts where all images should
    be minimized by default
    """
    min_images_for_accounts: list[str] = []
    dir_str: str = data_dir(base_dir)
    for subdir, dirs, _ in os.walk(dir_str):
        for account in dirs:
            if not is_account_dir(account):
                continue
            filename = os.path.join(subdir, account) + '/.minimize_all_images'
            if is_a_file(filename):
                min_images_for_accounts.append(account.split('@')[0])
        break
    return min_images_for_accounts


def set_minimize_all_images(base_dir: str,
                            nickname: str, domain: str,
                            minimize: bool,
                            min_images_for_accounts: []) -> None:
    """Add of remove a file indicating that all images for an account
    should be minimized by default
    """
    filename: str = \
        acct_dir(base_dir, nickname, domain) + '/.minimize_all_images'
    if minimize:
        if nickname not in min_images_for_accounts:
            min_images_for_accounts.append(nickname)
        if not is_a_file(filename):
            save_flag_file(filename,
                           'EX: set_minimize_all_images unable to write ' +
                           filename)
        return

    if nickname in min_images_for_accounts:
        min_images_for_accounts.remove(nickname)
    if is_a_file(filename):
        erase_file(filename,
                   'EX: unable to delete ' + filename)


def load_reverse_timeline(base_dir: str) -> []:
    """Loads flags for each user indicating whether they prefer to
    see reversed timelines
    """
    reverse_sequence: list[str] = []
    dir_str: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for acct in dirs:
            if not is_account_dir(acct):
                continue
            nickname: str = acct.split('@')[0]
            domain: str = acct.split('@')[1]
            reverse_filename: str = \
                acct_dir(base_dir, nickname, domain) + '/.reverse_timeline'
            if is_a_file(reverse_filename):
                if nickname not in reverse_sequence:
                    reverse_sequence.append(nickname)
        break
    return reverse_sequence


def save_reverse_timeline(base_dir: str, reverse_sequence: []) -> None:
    """Saves flags for each user indicating whether they prefer to
    see reversed timelines
    """
    dir_str: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(dir_str):
        for acct in dirs:
            if not is_account_dir(acct):
                continue
            nickname: str = acct.split('@')[0]
            domain: str = acct.split('@')[1]
            reverse_filename: str = \
                acct_dir(base_dir, nickname, domain) + '/.reverse_timeline'
            if nickname in reverse_sequence:
                if not is_a_file(reverse_filename):
                    save_flag_file(reverse_filename,
                                   'EX: failed to save reverse ' +
                                   reverse_filename)
            else:
                if is_a_file(reverse_filename):
                    erase_file(reverse_filename,
                               'EX: failed to delete reverse ' +
                               reverse_filename)
        break


def license_link_from_name(license_name: str) -> str:
    """Returns the license link from its name
    """
    if '://' in license_name:
        return license_name
    value_upper: str = license_name.upper()
    cc_strings1: list[str] = (
        'CC-BY-SA-NC', 'CC-BY-NC-SA', 'CC BY SA NC', 'CC BY NC SA'
    )
    cc_strings2: list[str] = (
        'CC-BY-SA', 'CC-SA-BY', 'CC BY SA', 'CC SA BY'
    )
    if string_contains(value_upper, cc_strings1):
        value = 'https://creativecommons.org/licenses/by-nc-sa/4.0'
    elif string_contains(value_upper, cc_strings2):
        value = 'https://creativecommons.org/licenses/by-sa/4.0'
    elif 'CC-BY-NC' in value_upper or 'CC BY NC' in value_upper:
        value = 'https://creativecommons.org/licenses/by-nc/4.0'
    elif 'CC-BY-ND' in value_upper or 'CC BY ND' in value_upper:
        value = 'https://creativecommons.org/licenses/by-nc-nd/4.0'
    elif 'CC-BY' in value_upper or 'CC BY' in value_upper:
        value = 'https://creativecommons.org/licenses/by/4.0'
    elif 'GFDL' in value_upper or 'GNU FREE DOC' in value_upper:
        value = 'https://www.gnu.org/licenses/fdl-1.3.html'
    elif 'OPL' in value_upper or 'OPEN PUBLICATION LIC' in value_upper:
        value = 'https://opencontent.org/openpub'
    elif 'PDDL' in value_upper or 'OPEN DATA COMMONS PUBLIC' in value_upper:
        value = 'https://opendatacommons.org/licenses/pddl'
    elif 'ODBL' in value_upper or 'OPEN DATA COMMONS OPEN' in value_upper:
        value = 'https://opendatacommons.org/licenses/odbl'
    elif 'ODC' in value_upper or 'OPEN DATA COMMONS ATTR' in value_upper:
        value = 'https://opendatacommons.org/licenses/by'
    elif 'OGL' in value_upper or 'OPEN GOVERNMENT LIC' in value_upper:
        value = \
            'https://www.nationalarchives.gov.uk/doc/open-government-licence'
    elif 'PDL' in value_upper or \
         'PUBLIC DOCUMENTATION LIC' in value_upper:
        value = 'http://www.openoffice.org/licenses/PDL.html'
    elif 'FREEBSD' in value_upper:
        value = 'https://www.freebsd.org/copyright/freebsd-doc-license'
    elif 'WTF' in value_upper:
        value = 'http://www.wtfpl.net/txt/copying'
    elif 'UNLICENSE' in value_upper:
        value = 'https://unlicense.org'
    else:
        value = 'https://creativecommons.org/publicdomain/zero/1.0'
    return value


def _get_escaped_chars() -> {}:
    """Returns escaped characters
    """
    return {
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&apos;"
    }


def escape_text(txt: str) -> str:
    """Escape text for inclusion in xml/rss
    """
    for orig, replacement in _get_escaped_chars().items():
        txt = txt.replace(orig, replacement)
    return txt


def unescaped_text(txt: str) -> str:
    """Escape text for inclusion in xml/rss
    """
    for orig, replacement in _get_escaped_chars().items():
        txt = txt.replace(replacement, orig)
    return txt


def valid_content_warning(summary: str) -> str:
    """Returns a validated content warning
    """
    cw_str: str = remove_html(summary)
    # hashtags within content warnings apparently cause a lot of trouble
    # so remove them
    if '#' in cw_str:
        cw_str = cw_str.replace('#', '').replace('  ', ' ')
    return remove_invalid_chars(cw_str)


def harmless_markup(post_json_object: {}) -> None:
    """render harmless any dangerous markup
    """
    if not isinstance(post_json_object['object'], dict):
        return

    remove_trash: list[str] = [' id="wordads-inline-marker"']

    for field_name in ('content', 'summary'):
        if post_json_object['object'].get(field_name):
            # tidy up content warnings
            if field_name == 'summary':
                summary: str = post_json_object['object'][field_name]
                post_json_object['object'][field_name] = \
                    valid_content_warning(summary)

            text: str = post_json_object['object'][field_name]

            # take out the trash
            for trash in remove_trash:
                if trash in text:
                    post_json_object['object'][field_name] = \
                        text.replace(trash, '')

            # remove things which would cause display issues
            if dangerous_markup(text, False, ['pre']):
                post_json_object['object'][field_name] = remove_html(text)
            post_json_object['object'][field_name] = \
                remove_markup_tag(text, 'pre')

        map_name: str = field_name + 'Map'
        if post_json_object['object'].get(map_name):
            if isinstance(post_json_object['object'][map_name], dict):
                map_dict: dict = post_json_object['object'][map_name].items()
                for lang, content in map_dict:
                    if not isinstance(content, str):
                        continue

                    # tidy up language mapped content warnings
                    if field_name == 'summary':
                        post_json_object['object'][map_name][lang] = \
                            valid_content_warning(content)
                        content: str = \
                            post_json_object['object'][map_name][lang]

                    # take out the trash
                    for trash in remove_trash:
                        if trash in content:
                            post_json_object['object'][map_name][lang] = \
                                content.replace(trash, '')

                    # remove things which would cause display issues
                    if dangerous_markup(content, False, ['pre']):
                        content: str = remove_html(content)
                        post_json_object['object'][map_name][lang] = \
                            content
                    content: str = post_json_object['object'][map_name][lang]
                    post_json_object['object'][map_name][lang] = \
                        remove_markup_tag(content, 'pre')
            else:
                print('WARN: harmless_markup unknown Map ' + map_name + ' ' +
                      str(post_json_object['object'][map_name]))


def ap_proxy_type(json_object: {}) -> str:
    """Returns a string indicating the proxy for an activitypub post
    or None if not proxied
    See https://codeberg.org/fediverse/fep/src/branch/main/feps/fep-fffd.md
    """
    if not json_object.get('proxyOf'):
        return None
    if not isinstance(json_object['proxyOf'], list):
        return None
    for proxy_dict in json_object['proxyOf']:
        if proxy_dict.get('protocol'):
            if isinstance(proxy_dict['protocol'], str):
                return proxy_dict['protocol']
    return None


def language_right_to_left(language: str) -> bool:
    """is the given language written from right to left?
    """
    rtl_languages: list[str] = ('ar', 'fa', 'he', 'yi')
    if language in rtl_languages:
        return True
    return False


def binary_is_image(filename: str, media_binary) -> bool:
    """Returns true if the given file binary data contains an image
    """
    if len(media_binary) < 13:
        return False
    filename_lower: str = filename.lower()
    bin_is_image: bool = False
    if filename_lower.endswith('.jpeg') or filename_lower.endswith('jpg'):
        if media_binary[6:10] in (b'JFIF', b'Exif'):
            bin_is_image = True
    elif filename_lower.endswith('.ico'):
        if media_binary.startswith(b'\x00\x00\x01\x00'):
            bin_is_image = True
    elif filename_lower.endswith('.png'):
        if media_binary.startswith(b'\211PNG\r\n\032\n'):
            bin_is_image = True
    elif filename_lower.endswith('.webp'):
        if media_binary.startswith(b'RIFF') and media_binary[8:12] == b'WEBP':
            bin_is_image = True
    elif filename_lower.endswith('.gif'):
        if media_binary[:6] in (b'GIF87a', b'GIF89a'):
            bin_is_image = True
    elif filename_lower.endswith('.avif'):
        if media_binary[4:12] == b'ftypavif':
            bin_is_image = True
    elif filename_lower.endswith('.heic'):
        if media_binary[4:12] == b'ftypmif1':
            bin_is_image = True
    elif filename_lower.endswith('.jxl'):
        if media_binary.startswith(b'\xff\n'):
            bin_is_image = True
    elif filename_lower.endswith('.svg'):
        if '<svg' in str(media_binary):
            bin_is_image = True
    return bin_is_image


def get_status_count(base_dir: str) -> int:
    """Get the total number of posts
    """
    status_ctr: int = 0
    accounts_dir: str = data_dir(base_dir)
    for _, dirs, _ in os.walk(accounts_dir):
        for acct in dirs:
            if not is_account_dir(acct):
                continue
            account_dir: str = os.path.join(accounts_dir, acct + '/outbox')
            for _, _, files2 in os.walk(account_dir):
                status_ctr += len(files2)
                break
        break
    return status_ctr


def lines_in_file(filename: str) -> int:
    """Returns the number of lines in a file
    """
    if is_a_file(filename):
        text: str = load_string(filename,
                                'EX: lines_in_file error reading ' + filename)
        if text:
            return len(text.split('\n'))
    return 0


def get_media_url_from_video(post_json_object: {}) -> (str, str, str,
                                                       str, str):
    """Within a Video post (eg peertube) return the media details
    """
    media_type = None
    media_url = None
    media_torrent = None
    media_magnet = None
    media_bencoded = None
    if not post_json_object.get('url'):
        return media_type, media_url, media_torrent, \
            media_magnet, media_bencoded
    if not isinstance(post_json_object['url'], list):
        return media_type, media_url, media_torrent, \
            media_magnet, media_bencoded
    for media_link in post_json_object['url']:
        if not isinstance(media_link, dict):
            continue
        if not media_link.get('mediaType'):
            continue
        if not media_link.get('href'):
            continue
        if media_link.get('tag'):
            media_tags: list[dict] = media_link['tag']
            if isinstance(media_tags, list):
                for tag_link in media_tags:
                    if not isinstance(tag_link, dict):
                        continue
                    if not tag_link.get('mediaType'):
                        continue
                    if not tag_link.get('href'):
                        continue
                    if tag_link['mediaType'] == 'video/mp4' or \
                       tag_link['mediaType'] == 'video/ogv':
                        media_type: str = tag_link['mediaType']
                        media_url: str = remove_html(tag_link['href'])
                        break
                if media_type and media_url:
                    continue
        if media_link['mediaType'] == 'application/x-bittorrent':
            media_torrent: str = remove_html(media_link['href'])
        if media_link['href'].startswith('magnet:'):
            media_magnet: str = remove_html(media_link['href'])
        elif media_link['href'].startswith('bencoded:'):
            media_bencoded: str = remove_html(media_link['href'])
        if media_link['mediaType'] != 'video/mp4' and \
           media_link['mediaType'] != 'video/ogv':
            continue
        if not media_url:
            media_type: str = media_link['mediaType']
            media_url: str = remove_html(media_link['href'])
    return media_type, media_url, media_torrent, media_magnet, media_bencoded


def get_media_url_from_torrent(post_json_object: {}) -> (str, str, str,
                                                         str, str):
    """Within a Torrent post return the media details
    """
    media_type = None
    media_url = None
    media_torrent = None
    media_magnet = None
    media_bencoded = None
    if not post_json_object.get('url'):
        return media_type, media_url, media_torrent, \
            media_magnet, media_bencoded
    if not isinstance(post_json_object['url'], list):
        return media_type, media_url, media_torrent, \
            media_magnet, media_bencoded
    for media_link in post_json_object['url']:
        if not isinstance(media_link, dict):
            continue
        if not media_link.get('mediaType'):
            continue
        if not media_link.get('href'):
            continue
        if media_link.get('tag'):
            media_tags: list[dict] = media_link['tag']
            if isinstance(media_tags, list):
                for tag_link in media_tags:
                    if not isinstance(tag_link, dict):
                        continue
                    if not tag_link.get('mediaType'):
                        continue
                    if not tag_link.get('href'):
                        continue
                    if tag_link['mediaType'] == 'application/x-bittorrent' or \
                       string_starts_with(tag_link['mediaType'],
                                          ('magnet:', 'bencoded:')):
                        if tag_link['mediaType'].startswith('magnet:'):
                            media_magnet: str = remove_html(media_link['href'])
                        elif tag_link['mediaType'].startswith('bencoded:'):
                            media_bencoded: str = \
                                remove_html(media_link['href'])
                        else:
                            media_torrent: str = \
                                remove_html(media_link['href'])
                        media_type: str = tag_link['mediaType']
                        media_url: str = remove_html(tag_link['href'])
                        break
                if media_type and media_url:
                    continue
        if media_link['mediaType'] == 'application/x-bittorrent':
            media_torrent: str = remove_html(media_link['href'])
        if media_link['href'].startswith('magnet:'):
            media_magnet: str = remove_html(media_link['href'])
        elif media_link['href'].startswith('bencoded:'):
            media_bencoded: str = remove_html(media_link['href'])
        if media_link['mediaType'] != 'video/mp4' and \
           media_link['mediaType'] != 'video/ogv':
            continue
        if not media_url:
            media_type: str = media_link['mediaType']
            media_url: str = remove_html(media_link['href'])
    return media_type, media_url, media_torrent, media_magnet, media_bencoded


def get_reply_to(post_json_object: {}) -> str:
    """Returns the reply to link from a post
    """
    if post_json_object.get('inReplyTo'):
        if not isinstance(post_json_object['inReplyTo'], str):
            if isinstance(post_json_object['inReplyTo'], dict):
                if post_json_object['inReplyTo'].get('id'):
                    reply_id: str = post_json_object['inReplyTo']['id']
                    if isinstance(reply_id, str):
                        return reply_id
            print('WARN: inReplyTo is not a string ' +
                  str(post_json_object['inReplyTo']))
            return ''
        return post_json_object['inReplyTo']
    if post_json_object.get('inReplyToBook'):
        if not isinstance(post_json_object['inReplyToBook'], str):
            if isinstance(post_json_object['inReplyToBook'], dict):
                if post_json_object['inReplyToBook'].get('id'):
                    reply_id: str = post_json_object['inReplyToBook']['id']
                    if isinstance(reply_id, str):
                        return reply_id
            print('WARN: inReplyToBook is not a string ' +
                  str(post_json_object['inReplyToBook']))
            return ''
        return post_json_object['inReplyToBook']
    return ''


def resembles_url(text: str) -> bool:
    """Does the given text look like a url?
    """
    if '://' in text and \
       ('.' in text or ('[' in text and ']' in text and ':' in text)) and \
       ' ' not in text and '<' not in text:
        return True
    return False


def resembles_domain(text: str) -> bool:
    """Does the given text resemble a domain?
    Why not use validators? It's so that exotic, potentially p2p domains
    may be used.
    """
    not_domain_chars: list[str] = (
        ' ', '/', '-', '<', ';', '"', '(', ')', '_', ',', '?', "'"
    )
    if string_contains(text, not_domain_chars):
        return False

    # conventional domain
    if '.' in text and '[' not in text and ']' not in text:
        return True

    # yggdrasil address
    if text.startswith('[') and text.endswith(']') and ':' in text:
        return True

    return False


def post_summary_contains_links(message_json: {}) -> bool:
    """check if the json post summary contains links
    """
    if not (message_json['object'].get('type') and
            message_json['object'].get('summary')):
        return False

    if message_json['object']['type'] not in ('Person',
                                              'Application', 'Group'):
        if len(message_json['object']['summary']) > 1024:
            actor_url: str = get_actor_from_post(message_json)
            print('INBOX: summary is too long ' +
                  actor_url + ' ' +
                  message_json['object']['summary'])
            return True
        if '://' in message_json['object']['summary']:
            actor_url: str = get_actor_from_post(message_json)
            print('INBOX: summary should not contain links ' +
                  actor_url + ' ' +
                  message_json['object']['summary'])
            return True
    else:
        if len(message_json['object']['summary']) > 4096:
            actor_url: str = get_actor_from_post(message_json)
            print('INBOX: person summary is too long ' +
                  actor_url + ' ' +
                  message_json['object']['summary'])
            return True
    return False


def convert_domains(calling_domain: str, referer_domain: str,
                    msg_str: str, http_prefix: str,
                    domain: str,
                    onion_domain: str,
                    i2p_domain: str,
                    yggdrasil_domain: str) -> str:
    """Convert domains to onion or i2p, depending upon who is asking
    """
    curr_http_prefix: str = http_prefix + '://'
    if _is_onion_request(calling_domain, referer_domain,
                         domain,
                         onion_domain):
        msg_str = msg_str.replace(curr_http_prefix +
                                  domain,
                                  'http://' +
                                  onion_domain)
    elif _is_i2p_request(calling_domain, referer_domain,
                         domain,
                         i2p_domain):
        msg_str = msg_str.replace(curr_http_prefix +
                                  domain,
                                  'http://' +
                                  i2p_domain)
    elif _is_yggdrasil_request(calling_domain, referer_domain,
                               domain,
                               yggdrasil_domain):
        msg_str = msg_str.replace(curr_http_prefix +
                                  domain,
                                  'http://' +
                                  yggdrasil_domain)
    return msg_str


def get_instance_url(calling_domain: str,
                     http_prefix: str,
                     domain_full: str,
                     onion_domain: str,
                     i2p_domain: str,
                     yggdrasil_domain: str) -> str:
    """Returns the URL for this instance
    """
    if calling_domain.endswith('.onion') and \
       onion_domain:
        instance_url: str = 'http://' + onion_domain
    elif (calling_domain.endswith('.i2p') and
          i2p_domain):
        instance_url: str = 'http://' + i2p_domain
    elif (is_yggdrasil_address(calling_domain) and
          yggdrasil_domain):
        instance_url: str = 'http://' + yggdrasil_domain
    else:
        instance_url: str = http_prefix + '://' + domain_full
    return instance_url


def contains_ipv4_address(path: str) -> bool:
    """Returns true if the given string contains an IP address
    """
    if '://' not in path:
        return False
    domain = path.split('://')[1]
    if '/' in domain:
        domain = domain.split('/')[0]
    if ' ' in domain:
        domain = domain.split(' ')[0]
    if '.' not in domain:
        return False
    domain_without_dots = domain.replace('.', '')
    if domain_without_dots.isdigit():
        return True
    return False


def check_bad_path(path: str, allow_local_network_access: bool):
    """for http GET or POST check that the path looks valid.
    This acts as an allowlist for paths, so that script kiddie stuff
    can be rejected at an early stage and not waste any more CPU resource
    """
    path_lower: str = path.lower()

    if path_lower == '/':
        return False

    bad_strings: list[str] = [
        '..', '/.', '%2e%2e', '%252e%252e', '/sftp.', '/sftp-',
        '/statistics', '/config/', 'settings.', 'credentials',
        '/packs/', '/backend/', '/apis/', '/laravel/', '/js/',
        '/root/', '/webmail/', '/mail/', '/cgi-bin', '.php?'
    ]

    # allow /.well-known/...
    if '/.' in path_lower:
        good_starts: list[str] = (
            '/.well-known/', '/users/.well-known/'
        )
        if string_starts_with(path_lower, good_starts):
            bad_strings: list[str] = ['..', '%2e%2e', '%252e%252e']

    if path_lower.startswith('/wp-'):
        return True

    bad_endings: list[str] = (
        '.json', '.js', '.ts', '.py', '.php', '.bak', '.env', '.local',
        '.sh', '.yml', '.yaml', '.rs', '.ru', '.old', '.backup', '~', '.c',
        '.ini', '.db', '.stage', '.prod', '.alfa', '.sql', '.conf', '.hcl',
        '.log', '.toml', '.tfvars', '.tfstate', '/env', '.ovpn',
        '.properties', '-s3fs', '.axd', '.tar', '.gz', '.zip', '.config',
        '.save', '_log', '.pem', '.gradle', '.lock', '.rb', '.inc',
        '.aspx', '.asa', '.asax', '.kv', '.php7', '/graphql', '.sqlite',
        '.codekit', '.codekit3', '.prisma', '.cfg', '.sdb', '.ppk',
        '%2eenv', '.action', '.jira', '.do', '.doc', '.docx', '.eml',
        '.msg', '.odt', '.pages', '.rtf', '.tex', '.key', '.xls', '.xlsx',
        '.mdb', '.odb', '.crypt14', '.apk', '.bat', '.run', '.jar', '.java',
        '.ipa', '.app', '.bin', '.asp', '.cer', '.cfm', '.csr', '.xhtml',
        '.crx', '.xpi', '.dll', '.sys', '.drv', '.pkg', '.deb', '.iso',
        '.lua', '.pl', '.kt', '.cs', '.tmp', '.torrent'
    )
    if string_ends_with(path_lower, bad_endings):
        import_export: bool = False
        if path_lower.endswith('.zip') or path_lower.endswith('.gz'):
            import_export_paths: list[str] = ('/imports/', '/exports/')
            if string_starts_with(path_lower, import_export_paths):
                import_export = True
        if not import_export:
            return True

    if '/.ghost/activitypub/' in path_lower and '/.' in bad_strings:
        bad_strings.remove('/.')

    if string_contains(path_lower, bad_strings):
        return True

    if not allow_local_network_access:
        if contains_ipv4_address(path_lower):
            return True

    # use an allowlist of expected path beginnings, otherwhise
    # it becomes a whack-a-mole
    permitted_paths: list[str] = (
        '/@', '/%40', '/about', '/info', '/login', '/signin', '/signup',
        '/epicyon.css', '/calendar.css', '/blog.css', '/graph.css',
        '/options.css', '/search.css', '/links.css', '/podcast.css',
        '/suspended.css', '/follow.css', '/login.css', '/welcome.css',
        '/signon', '/subscription', '/subscribe', '/users/',
        '/actor', '/api/v1/', '/api/v2/', '/health', '/status',
        '/robots.txt', '/.well-known/', '/nodeinfo', '/trust.txt',
        '/logout', '/music', '/nowplaying', '/manifest.json',
        '/browserconfig.xml', '/favicons/', '/bots.txt', '/catalog',
        '/wantedItems', '/fonts/', '/sharedinbox', '/categories.xml',
        '/newswire.xml', '/blog/', '/blogs/', '/terms',
        '/about', '/info', '/specification', '/protocol', '/activitypub',
        '/manual', '/usermanual', '/userguide',
        '/logo72.png', '/logo96.png', '/logo128.png',
        '/logo144.png', '/logo150.png', '/logo192.png',
        '/logo256.png', '/logo512.png',
        '/apple-touch-icon.png', '/favicon.ico',
        '/screenshot1.jpg', '/screenshot2.jpg',
        '/login.', '/qrcode.png', '/qrcode_lxmf.png',
        '/qrcode_ricochet.png', '/qrcode_enigma.png',
        '/qrcode_briar.png', '/defaultprofilebackground',
        '/emoji/', '/system/media_attachments/files/', '/media/'
        '/ontologies/', '/data/', '/sharefiles/',
        '/icons/', '/activitypub-tutorial-',
        '/manual-', '/helpimages/', '/avatars/', '/tags/',
        '/labels/', '/tagmaps/', '/security.txt', '/config.json',
        '/accounts/', '/inbox', '/calendars/', '/members/',
        '/newswire_favicon.ico', '/options-background',
        '/system/accounts/avatars/', '/login-background',
        '/system/accounts/headers/',
        '/search-background', '/podcast-background',
        '/follow-background', '/shares-background',
        '/calendar-background', '/welcome-background'
    )
    if not string_starts_with(path_lower, permitted_paths):
        return True

    return False


def set_premium_account(base_dir: str, nickname: str, domain: str,
                        flag_state: bool) -> bool:
    """ Set or clear the premium account flag
    """
    premium_filename: str = acct_dir(base_dir, nickname, domain) + '/.premium'
    if is_a_file(premium_filename):
        if not flag_state:
            if not erase_file(premium_filename,
                              'EX: unable to remove premium flag ' +
                              premium_filename):
                return False
    else:
        if flag_state:
            if not save_flag_file(premium_filename,
                                  'EX: unable to set premium flag ' +
                                  premium_filename):
                return False
    return True


def string_starts_with(text: str, possible_begin: []) -> bool:
    """ Does the given text start with at least one of the beginnings
    """
    for start_str in possible_begin:
        if text.startswith(start_str):
            return True
    return False


def string_ends_with(text: str, possible_endings: []) -> bool:
    """ Does the given text end with at least one of the endings
    """
    for ending in possible_endings:
        if text.endswith(ending):
            return True
    return False


def string_contains(text: str, possible_substrings: []) -> bool:
    """ Does the given text contain at least one of the possible substrings
    """
    for substring in possible_substrings:
        if substring in text:
            return True
    return False


def remove_link_tracking(url: str) -> str:
    """ Removes any web link tracking, such as utm_medium, utm_campaign
    or utm_source
    """
    if '?utm_' not in url:
        return url
    return url.split('?utm_')[0]


def get_image_file(base_dir: str, name: str, directory: str,
                   theme: str) -> (str, str):
    """returns the filenames for an image with the given name
    """
    banner_extensions = get_image_extensions()
    banner_file: str = ''
    banner_filename: str = ''
    im_name: str = name
    for ext in banner_extensions:
        banner_file_test: str = im_name + '.' + ext
        banner_filename_test: str = directory + '/' + banner_file_test
        if not is_a_file(banner_filename_test):
            continue
        banner_file = banner_file_test
        banner_filename = banner_filename_test
        return banner_file, banner_filename
    # if not found then use the default image
    curr_theme: str = 'default'
    if theme:
        curr_theme = theme
    directory = base_dir + '/theme/' + curr_theme
    for ext in banner_extensions:
        banner_file_test: str = name + '.' + ext
        banner_filename_test: str = directory + '/' + banner_file_test
        if not is_a_file(banner_filename_test):
            continue
        banner_file = name + '_' + curr_theme + '.' + ext
        banner_filename = banner_filename_test
        break
    return banner_file, banner_filename


def get_watermark_file(base_dir: str,
                       nickname: str, domain: str) -> (str, str):
    """Gets the filename for watermarking when an image is attached to a post
    """
    account_dir: str = acct_dir(base_dir, nickname, domain)
    watermark_file, watermark_filename = \
        get_image_file(base_dir, 'watermark_image', account_dir, '')
    return watermark_file, watermark_filename


def replace_strings(text: str, replacements: {}) -> str:
    """Does a series of string replacements
    """
    for orig_str, new_str in replacements.items():
        text = text.replace(orig_str, new_str)
    return text


def account_is_indexable(actor_json: {}) -> bool:
    """Returns true if the given actor is indexable
    """
    if 'indexable' not in actor_json:
        return False
    if isinstance(actor_json['indexable'], bool):
        return actor_json['indexable']
    if isinstance(actor_json['indexable'], list):
        if '#Public' in str(actor_json['indexable']) or \
           'as:Public' in str(actor_json['indexable']):
            return True
    elif isinstance(actor_json['indexable'], str):
        if '#Public' in actor_json['indexable'] or \
           'as:Public' in actor_json['indexable']:
            return True
    return False


def browser_supports_download_filename(ua_str: str) -> bool:
    """Does the browser indicated by the user agent string support specifying
    a default download filename?
    https://developer.mozilla.org/en-US/docs/Web/HTML/Element/a#download
    https://www.w3schools.com/howto/howto_html_download_link.asp
    """
    if 'mozilla' in ua_str or 'firefox' in ua_str:
        return True
    return False


def load_instance_software(base_dir: str) -> {}:
    """For each domain encountered this stores the instance type
    such as mastodon, epicyon, pixelfed, etc
    """
    instance_software_filename: str = \
        data_dir(base_dir) + '/instance_software.json'
    if is_a_file(instance_software_filename):
        instance_software_json: dict = load_json(instance_software_filename)
        if instance_software_json:
            return instance_software_json
    return {}


def chatbot_nicknames() -> []:
    """Returns a list of common chatbot usernames/nicknames
    """
    return ('gemini', 'chatgpt', 'copilot')


def get_event_categories() -> []:
    """Returns event categories
    https://codeberg.org/fediverse/fep/src/branch/main/fep/8a8e/fep-8a8e.md
    """
    return (
        'ARTS',
        'AUTO_BOAT_AIR',
        'BOOK_CLUBS',
        'BUSINESS',
        'CAUSES',
        'CLIMATE_ENVIRONMENT',
        'COMMUNITY',
        'COMEDY',
        'CRAFTS',
        'CREATIVE_JAM',
        'DIY_MAKER_SPACES',
        'FAMILY_EDUCATION',
        'FASHION_BEAUTY',
        'FESTIVALS',
        'FILM_MEDIA',
        'FOOD_DRINK',
        'GAMES',
        'INCLUSIVE_SPACES',
        'LANGUAGE_CULTURE',
        'LEARNING',
        'LGBTQ',
        'MEETING',
        'MEDITATION_WELLBEING',
        'MOVEMENTS_POLITICS',
        'MUSIC',
        'NETWORKING',
        'OUTDOORS_ADVENTURE',
        'PARTY',
        'PERFORMING_VISUAL_ARTS',
        'PETS',
        'PHOTOGRAPHY',
        'SCIENCE_TECH',
        'SPIRITUALITY_RELIGION_BELIEFS',
        'SPORTS',
        'THEATRE',
        'WORKSHOPS_SKILL_SHARING'
    )


def replace_embedded_map_with_link(text: str, translate: {}) -> str:
    """Replaces an embedded OSM map with a link to the map location
    """
    if '<details>' not in text:
        return text
    map_str_start: str = 'https://www.openstreetmap.org'
    map_str: str = 'src="' + map_str_start
    if map_str not in text:
        return text
    sections: list[str] = text.split('<details>')
    for section_str in sections:
        if '</details>' not in section_str:
            continue
        section_str: str = \
            '<details>' + section_str.split('</details>')[0] + '</details>'
        if map_str not in section_str:
            continue
        # get the map url
        map_url: str = map_str_start + section_str.split(map_str)[1]
        if '"' not in map_url:
            continue
        map_url = map_url.split('"')[0]
        show_map_str: str = 'Show Map'
        if translate.get('Show Map'):
            show_map_str = translate['Show Map']
        map_link: str = \
            '<a href="' + map_url + \
            '" target="_blank" rel="nofollow noopener noreferrer">' + \
            show_map_str + '</a>'
        # replace the iframe with a link
        text = text.replace(section_str, map_link)
    return text


def is_private_browser(ua_str: str) -> bool:
    """Does the given user agent indicate that the browser is specialised
    for privacy?
    """
    ua_str_lower: str = ua_str.lower()
    if string_contains(ua_str_lower,
                       ('librewolf', 'privacy', 'private')):
        return True
    return False


def get_preferred_username(actor: {}, system_language: str) -> str:
    """Returns the preferred username from the given actor
    """
    if 'preferredUsernameMap' in actor:
        if isinstance(actor['preferredUsernameMap'], dict):
            if actor['preferredUsernameMap'].get(system_language):
                username: str = \
                    actor['preferredUsernameMap'][system_language]
                if isinstance(username, str):
                    return username
    return actor['preferredUsername']


def url_text_to_number(url: str) -> str:
    """converts url text or collection name to a number string used as an id
    """
    hash_result = get_sha_256(url)
    return base64.b64encode(hash_result).decode('utf-8')
