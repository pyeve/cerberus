# -*- coding: utf-8 -*-

import sys

import pytest

from cerberus import schema_registry, rules_set_registry, DocumentError, Validator
from cerberus.tests import (
    assert_document_error,
    assert_fail,
    assert_normalized,
    assert_schema_error,
    assert_success,
)


def test_schema_registry_simple():
    schema_registry.add('foo', {'bar': {'type': 'string'}})
    schema = {'a': {'schema': 'foo'}, 'b': {'schema': 'foo'}}
    document = {'a': {'bar': 'a'}, 'b': {'bar': 'b'}}
    assert_success(document, schema)


def test_top_level_reference():
    schema_registry.add('peng', {'foo': {'type': 'integer'}})
    document = {'foo': 42}
    assert_success(document, 'peng')


def test_rules_set_simple():
    rules_set_registry.add('foo', {'type': 'integer'})
    assert_success({'bar': 1}, {'bar': 'foo'})
    assert_fail({'bar': 'one'}, {'bar': 'foo'})


def test_allow_unknown_as_reference():
    rules_set_registry.add('foo', {'type': 'number'})
    v = Validator(allow_unknown='foo')
    assert_success({0: 1}, {}, v)
    assert_fail({0: 'one'}, {}, v)


def test_recursion():
    rules_set_registry.add('self', {'type': 'dict', 'allow_unknown': 'self'})
    v = Validator(allow_unknown='self')
    assert_success({0: {1: {2: {}}}}, {}, v)


def test_nesting_distance_limit_rejects_too_deep_documents():
    # A recursive schema fed a deeply nested document must raise a DocumentError
    # instead of exhausting the interpreter's call stack with an uncaught
    # RecursionError. See https://github.com/pyeve/cerberus (reported privately).
    schema_registry.add('rec_node', {'child': {'type': 'dict', 'schema': 'rec_node'}})
    schema = schema_registry.get('rec_node')

    def nested(depth):
        document = current = {}
        for _ in range(depth):
            current['child'] = {}
            current = current['child']
        return document

    class LimitedValidator(Validator):
        max_nesting_distance = 5

    # a document right at the limit still validates
    assert_success(nested(5), schema, LimitedValidator())
    # one level deeper is rejected with a DocumentError (not a RecursionError)
    assert_document_error(nested(6), schema, LimitedValidator())
    # the default limit likewise converts an over-deep document into a DocumentError
    assert_document_error(nested(1000), schema)


def test_nesting_distance_limit_with_recursive_anyof():
    # Recursive schemas built with *anyof* consume more stack frames per level;
    # a deeply nested document must still raise DocumentError, never RecursionError.
    schema_registry.add(
        'rec_anyof',
        {
            'child': {
                'anyof': [{'type': 'integer'}, {'type': 'dict', 'schema': 'rec_anyof'}]
            }
        },
    )
    schema = schema_registry.get('rec_anyof')

    def nested(depth):
        document = current = {}
        for _ in range(depth - 1):
            current['child'] = {}
            current = current['child']
        current['child'] = 1  # integer leaf satisfies the anyof
        return document

    # a shallow document validates fine
    assert_success(nested(5), schema)
    # a deeply nested one is rejected with DocumentError (not RecursionError)
    assert_document_error(nested(1000), schema)


def test_nesting_distance_limit_during_normalization():
    # normalized() goes through the same child-validator machinery as validate().
    schema_registry.add('rec_norm', {'child': {'type': 'dict', 'schema': 'rec_norm'}})
    schema = schema_registry.get('rec_norm')

    def nested(depth):
        document = current = {}
        for _ in range(depth):
            current['child'] = {}
            current = current['child']
        return document

    class LimitedValidator(Validator):
        max_nesting_distance = 5

    # at the limit, normalization returns the document
    assert LimitedValidator().normalized(nested(5), schema) is not None
    # beyond it, a DocumentError is raised instead of a RecursionError
    with pytest.raises(DocumentError):
        LimitedValidator().normalized(nested(6), schema)


def test_recursion_error_is_converted_to_document_error():
    # The nesting cap handles the common case, but the frames consumed per level
    # depend on the rules in play and the interpreter's recursion limit may be
    # lowered, so validate()/normalized() also catch RecursionError as a safety net.
    schema_registry.add('rec_net', {'child': {'type': 'dict', 'schema': 'rec_net'}})
    schema = schema_registry.get('rec_net')

    def nested(depth):
        document = current = {}
        for _ in range(depth):
            current['child'] = {}
            current = current['child']
        return document

    class HugeLimitValidator(Validator):
        max_nesting_distance = 10**9  # effectively disable the cap

    original_limit = sys.getrecursionlimit()
    sys.setrecursionlimit(300)
    try:
        with pytest.raises(DocumentError):
            HugeLimitValidator().validate(nested(5000), schema)
        with pytest.raises(DocumentError):
            HugeLimitValidator().normalized(nested(5000), schema)
    finally:
        sys.setrecursionlimit(original_limit)


def test_references_remain_unresolved(validator):
    rules_set_registry.extend(
        (('boolean', {'type': 'boolean'}), ('booleans', {'valuesrules': 'boolean'}))
    )
    validator.schema = {'foo': 'booleans'}
    assert 'booleans' == validator.schema['foo']
    assert 'boolean' == rules_set_registry._storage['booleans']['valuesrules']


def test_rules_registry_with_anyof_type():
    rules_set_registry.add('string_or_integer', {'anyof_type': ['string', 'integer']})
    schema = {'soi': 'string_or_integer'}
    assert_success({'soi': 'hello'}, schema)


def test_schema_registry_with_anyof_type():
    schema_registry.add('soi_id', {'id': {'anyof_type': ['string', 'integer']}})
    schema = {'soi': {'schema': 'soi_id'}}
    assert_success({'soi': {'id': 'hello'}}, schema)


def test_normalization_with_rules_set():
    # https://github.com/pyeve/cerberus/issues/283
    rules_set_registry.add('foo', {'default': 42})
    assert_normalized({}, {'bar': 42}, {'bar': 'foo'})
    rules_set_registry.add('foo', {'default_setter': lambda _: 42})
    assert_normalized({}, {'bar': 42}, {'bar': 'foo'})
    rules_set_registry.add('foo', {'type': 'integer', 'nullable': True})
    assert_success({'bar': None}, {'bar': 'foo'})


def test_rules_set_with_dict_field():
    document = {'a_dict': {'foo': 1}}
    schema = {'a_dict': {'type': 'dict', 'schema': {'foo': 'rule'}}}

    # the schema's not yet added to the valid ones, so test the faulty first
    rules_set_registry.add('rule', {'tüpe': 'integer'})
    assert_schema_error(document, schema)

    rules_set_registry.add('rule', {'type': 'integer'})
    assert_success(document, schema)
